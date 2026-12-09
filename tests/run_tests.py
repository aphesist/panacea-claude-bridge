#!/usr/bin/env python3
"""End-to-end test of the multi-lab bridge against mock agents, in a throwaway HOME (never touches the real chat,
state, keyring or the owner's Claude). Run: python3 tests/run_tests.py"""
import json, os, pathlib, shutil, subprocess, sys, tempfile, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPO = pathlib.Path(__file__).resolve().parent.parent
HOME = pathlib.Path(tempfile.mkdtemp(prefix="panacea-bridge-test-"))
os.environ["HOME"] = str(HOME)         # this process too: providers.py (imported below) must read the throwaway HOME, never the real one
os.environ["PATH"] = f"{HOME}/.local/bin:" + os.environ.get("PATH", "")
PORT = 47399
ORPORT = 47398             # the mock OpenRouter API
PY = sys.executable
FAIL = []


OR_SEEN = []               # what the mock OpenRouter received: (authorization header, request body)


class MockOpenRouter(BaseHTTPRequestHandler):
    """OpenAI-compatible /chat/completions with SSE. Words in the last user message pick the behaviour."""
    def log_message(self, *a): pass
    def _err(self, code, msg):
        b = json.dumps({"error": {"message": msg, "code": code}}).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
        OR_SEEN.append((self.headers.get("Authorization"), body))
        msgs = body["messages"]
        last_user = next(m["content"] for m in reversed(msgs) if m["role"] == "user")
        words = str(last_user).split("(New message:)")[-1].split()
        for w_, code, msg in (("ratelimit", 429, "Rate limit exceeded: too many requests"), ("nomodel", 404, "No endpoints found for x/y"),
                              ("toolong", 400, "This model's maximum context length is 8192 tokens"), ("badkey", 401, "No auth credentials found"),
                              ("nocredit", 402, "Insufficient credits")):
            if w_ in words:
                return self._err(code, msg)
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        def chunk(delta, finish=None):
            self.wfile.write(("data: " + json.dumps({"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}) + "\n\n").encode()); self.wfile.flush()
        self.wfile.write(b": OPENROUTER PROCESSING\n\n")
        tool_result = next((m for m in reversed(msgs) if m["role"] == "tool"), None)
        if "notebook" in words and tool_result is None:
            name = next(t["function"]["name"] for t in body.get("tools") or [] if t["function"]["name"].endswith("notebook_read"))
            chunk({"content": "Let me look. "})
            chunk({"tool_calls": [{"index": 0, "id": "call_1", "type": "function", "function": {"name": name, "arguments": ""}}]})
            chunk({"tool_calls": [{"index": 0, "function": {"arguments": "{}"}}]}, "tool_calls")
        else:
            sysm = "yes" if msgs[0]["role"] == "system" else "no"
            text = ("Notebook says: " + str(tool_result["content"])[:20].replace("\n", " ")) if tool_result else \
                   "Echo[or/%s] sys=%s hist=%d tools=%d" % (body["model"], sysm, len(msgs), len(body.get("tools") or []))
            for i in range(0, len(text), 8):
                chunk({"content": text[i:i + 8]})
            chunk({}, "stop")
        self.wfile.write(b"data: [DONE]\n\n"); self.wfile.flush()


def w(path, text, mode=None):
    path = HOME / path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if mode:
        path.chmod(mode)


def setup(first="account", **prefs):
    labs = {
        "mock": {"name": "Mock", "kind": "acp", "cli": "python3", "argv": [PY, str(REPO / "tests/mock_acp_agent.py")], "keyenv": ["MOCK_KEYVAR"], "env": {"MOCK_NAME": "mock"}},
        "mockask": {"name": "MockAsk", "kind": "acp", "cli": "python3", "argv": [PY, str(REPO / "tests/mock_acp_agent.py")], "env": {"MOCK_NAME": "mockask", "MOCK_ASKREAD": "1"}},
        "mock2": {"name": "Mock2", "kind": "acp", "cli": "python3", "argv": [PY, str(REPO / "tests/mock_acp_agent.py")], "env": {"MOCK_NAME": "mock2"}},
        "mockload": {"name": "MockLoad", "kind": "acp", "cli": "python3", "argv": [PY, str(REPO / "tests/mock_acp_agent.py")], "env": {"MOCK_NAME": "ml", "MOCK_LOAD": "1"}},
        "mockauth": {"name": "MockAuth", "kind": "acp", "cli": "python3", "argv": [PY, str(REPO / "tests/mock_acp_agent.py")], "keyenv": ["MOCK_KEYVAR"],
                     "env": {"MOCK_NAME": "ma", "MOCK_AUTHMETHODS": "1", "MOCK_LOG": str(HOME / "auth.log")}},
        "mockcx": {"name": "MockCodex", "kind": "codex", "cli": "python3", "argv": [PY, str(REPO / "tests/mock_codex_app_server.py")]},
        "mockflag": {"name": "MockFlag", "kind": "acp", "cli": "python3", "argv": [PY, str(REPO / "tests/mock_acp_agent.py")],
                     "mcpFlag": "--mcp-json", "env": {"MOCK_NAME": "mf", "MOCK_LOG": str(HOME / "flag.log")}},
        "mockor": {"name": "MockRouter", "kind": "openrouter", "cli": None, "url": f"http://127.0.0.1:{ORPORT}/api/v1", "keyenv": ["OPENROUTER_API_KEY"]},
        "ghost": {"name": "Ghost", "kind": "acp", "cli": "no-such-cli-xyz", "argv": ["no-such-cli-xyz", "--acp"]},
    }
    w(".config/panacea-ai/providers.json", json.dumps(labs))
    w(".config/panacea-ai/prefs.json", json.dumps({"first": first, **prefs}))
    st = {k: {"account": {"signedIn": True}, "key": {"saved": k in ("mock", "mockauth", "mockor")}} for k in labs}
    st["mockor"]["account"]["signedIn"] = False
    w(".local/bin/panacea-ai", "#!/bin/sh\necho '%s'\n" % json.dumps({"labs": st}), 0o755)


def bridge():
    env = {"HOME": str(HOME), "PATH": f"{HOME}/.local/bin:/usr/bin:/bin", "PANACEA_BRIDGE_PORT": str(PORT), "LANG": "C.UTF-8"}
    p = subprocess.Popen([PY, "-I", str(REPO / "bridge.py")], env=env, stdout=subprocess.DEVNULL, stderr=open(HOME / "bridge.err", "w"))
    tok = HOME / ".config/panacea-claude/token"
    for _ in range(100):
        if tok.exists() and tok.read_text().strip():
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=1)
            except urllib.error.HTTPError:
                break
            except OSError:
                pass
            else:
                break
        time.sleep(0.1)
    return p, tok.read_text().strip()


def post(tok, model, content, path="/v1/chat/completions"):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=json.dumps({"model": model, "messages": [{"role": "user", "content": content, "at": 1}]}).encode(),
                                 headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=60))


def last():
    return json.loads((HOME / ".cache/panacea-claude/live.json").read_text())["last"]


def check(name, cond, info=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  -> " + str(info)[:300]))
    if not cond:
        FAIL.append(name)


def answerer(choice, seen, many=False):
    def run():
        ap = HOME / ".cache/panacea-claude/approval.json"
        for _ in range(300 if many else 100):
            try:
                a = json.loads(ap.read_text())
            except (OSError, ValueError):
                a = {}
            if a.get("id"):
                if not any(x["id"] == a["id"] for x in seen):
                    seen.append(a)
                    subprocess.run([PY, "-I", str(REPO / "approve-mcp.py"), "--answer", a["id"], choice], env={"HOME": str(HOME)})
                    if not many:
                        return
            time.sleep(0.1)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


# a stand-in for the claude CLI: records its argv, answers "ok" (or fails with the text after FAIL:) in stream-json
w(".local/bin/claude", """#!/usr/bin/env python3
import json, os, sys
if "--version" in sys.argv:
    print("2.1.339 (Claude Code)"); sys.exit(0)
open(os.path.expanduser("~/claude-argv.json"), "w").write(json.dumps(sys.argv[1:]))
line = sys.stdin.readline()
prompt = json.loads(line)["message"]["content"] if line.strip() else ""
prompt = prompt if isinstance(prompt, str) else " ".join(b.get("text", "") for b in prompt)
print(json.dumps({"type": "system", "subtype": "init", "session_id": "fake-session"}), flush=True)
print(json.dumps({"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": prompt}]}}), flush=True)
if "FAIL:" in prompt:
    print(json.dumps({"type": "result", "is_error": True, "result": prompt.split("FAIL:", 1)[1].strip(), "session_id": "fake-session"}), flush=True)
else:
    print(json.dumps({"type": "result", "is_error": False, "result": "ok from fake claude", "session_id": "fake-session"}), flush=True)
""", 0o755)
w(".local/bin/notify-send", "#!/bin/sh\necho 1\nsleep 20\n", 0o755)        # no real notifications from the test
w(".local/bin/gdbus", "#!/bin/sh\nexit 0\n", 0o755)
w(".local/bin/secret-tool", "#!/bin/sh\necho sk-test-fake-key\n", 0o755)
setup()
orsrv = ThreadingHTTPServer(("127.0.0.1", ORPORT), MockOpenRouter)
threading.Thread(target=orsrv.serve_forever, daemon=True).start()
proc, tok = bridge()
try:
    r = post(tok, "mock:fast", "hello there")
    c = r["choices"][0]["message"]["content"]
    check("acp plain reply streams and carries the model", "Echo[mock/fast]" in c and "key=no" in c, c)
    check("account mode: no key in env", "key=no" in c)
    check("live.last carries lab + model", last()["lab"] == "mock" and last()["labName"] == "Mock" and last()["model"] == "fast", last())
    check("first turn: no switched", last()["switched"] is None and last()["err"] is None)
    check("fresh session gets the brief + journal handoff", "fresh=yes" in c)

    for mode in ("deltas", "cumul", "interleave"):
        seen = {}
        stop = threading.Event()
        def poll():
            while not stop.is_set():
                try:
                    for s in json.loads((HOME / ".cache/panacea-claude/live.json").read_text()).get("steps") or []:
                        if s.get("k") == "text":
                            seen.setdefault(s.get("id"), []).append(s["t"])
                except (OSError, ValueError):
                    pass
                time.sleep(0.03)
        th = threading.Thread(target=poll, daemon=True); th.start()
        r = post(tok, "mock:fast", mode)
        stop.set(); th.join()
        c = r["choices"][0]["message"]["content"]
        tl = [s for s in last()["timeline"] if s.get("k") == "text"]
        want = 1 if mode == "interleave" else 1
        check("acp %s: text steps have stable ids, each grows in place" % mode,
              None not in seen and all(all(b.startswith(a) for a, b in zip(v, v[1:])) for v in seen.values()), seen)
        check("acp %s: at most one block per side of the tool" % mode, len(seen) <= 2, seen)
        check("acp %s: the reply is the last text only" % mode, c.startswith("The bridge is fine") if mode == "interleave" else c.startswith("I will look") , c)
        check("acp %s: no duplicate text in the timeline" % mode, len({s["t"] for s in tl}) == len(tl) and len(tl) <= 1, tl)

    r = post(tok, "mock2:x", "next")
    check("switch recorded", last()["switched"] and last()["switched"]["to"] == "mock2" and last()["switched"]["from"] == "mock", last()["switched"])
    check("response carries panacea meta", r["panacea"]["labName"] == "Mock2")

    r = post(tok, "mockload:m", "one"); c1 = r["choices"][0]["message"]["content"]
    r = post(tok, "mockload:m", "two"); c2 = r["choices"][0]["message"]["content"]
    check("session continuity: 2nd turn resumes, no brief, history replay hidden", "fresh=no" in c2 and "REPLAYED" not in c2, c2)
    check("state keeps a session per lab", (json.loads((HOME / ".local/state/panacea-claude/labs.json").read_text())["sessions"]).get("mockload", "").startswith("s-ml"))
    r = post(tok, "mock:fast", "back"); c = r["choices"][0]["message"]["content"]
    check("switching back re-briefs the lab (handoff)", "fresh=yes" in c, c)

    # tools and approvals
    r = post(tok, "mock:fast", "tool"); tl = last()["timeline"]
    check("read-only command: a tool row, no card", any(s["k"] == "tool" and "echo hi" in s["t"] for s in tl) and not any(s["k"] == "card" for s in tl), tl)
    seen = []; answerer("allow", seen); r = post(tok, "mock:fast", "write"); tl = last()["timeline"]
    check("edit asks: approval card carries lab + name", seen and seen[0].get("lab") == "mock" and seen[0].get("labName") == "Mock" and seen[0]["title"] == "Edit a file", seen)
    check("approved edit becomes a Done card", any(s["k"] == "card" and s["decision"] == "allow" and s["ok"] for s in tl), tl)
    seen = []; answerer("deny", seen); r = post(tok, "mock:fast", "write"); tl = last()["timeline"]
    check("denied edit is recorded as denied/failed", any(s["k"] == "card" and s["decision"] == "deny" and not s["ok"] for s in tl), tl)
    seen = []; answerer("allow", seen); post(tok, "mock:fast", "danger")
    check("destructive command always asks", seen and "rm -r" in seen[0]["body"], seen)
    setup(pc=False); r = post(tok, "mock:fast", "write"); tl = last()["timeline"]
    check("PC ability off: refused without a card", not any(s["k"] == "card" for s in tl) and any(s["k"] == "tool" and s.get("err") for s in tl), tl)
    setup(pcAsk=False); r = post(tok, "mock:fast", "write"); tl = last()["timeline"]
    check("ask-first off: allowed without a card", not any(s["k"] == "card" for s in tl) and any(s["k"] == "tool" and s.get("done") and not s.get("err") for s in tl), tl)
    setup()

    # Claude-shaped steps: an agent's own tool names and inputs become Claude's (Read / Grep / Glob / Bash / Edit / WebSearch ...)
    seen = []; answerer("allow", seen); post(tok, "mock:fast", "steps"); tl = last()["timeline"]
    by = {s["id"]: s for s in tl if s["k"] in ("tool", "card")}
    def step(tid): return next((s for s in tl if s.get("id") == tid), {})
    g = {k: step(k) for k in ("g1", "g2", "g3", "g4", "g5", "g6", "g7", "g8", "g9")}
    check("grep -> Grep: 'Searching files for <pattern>', path in the detail", g["g1"].get("n") == "Grep" and g["g1"]["t"] == "Searching files for def foo" and g["g1"]["d"] == "def foo in /tmp/proj", g["g1"])
    check("read_file -> Read: 'Reading <file>'", g["g2"].get("n") == "Read" and g["g2"]["t"] == "Reading /tmp/proj/a.py" and g["g2"]["d"] == "/tmp/proj/a.py", g["g2"])
    check("run_terminal_command -> Bash: the command shown, read-only runs without a card", g["g3"].get("n") == "Bash" and g["g3"]["t"] == "Running ls -la /tmp/proj" and g["g3"]["d"] == "ls -la /tmp/proj", g["g3"])
    check("glob -> Glob", g["g4"].get("n") == "Glob" and g["g4"]["t"] == "Looking for **/*.qml", g["g4"])
    check("list_dir -> Bash ls", g["g5"].get("n") == "Bash" and g["g5"]["t"] == "Running ls /tmp/proj", g["g5"])
    check("web_search -> WebSearch", g["g6"].get("n") == "WebSearch" and g["g6"]["t"] == "Searching the web: quickshell tooltip", g["g6"])
    check("web_fetch -> WebFetch with the URL", g["g7"].get("n") == "WebFetch" and g["g7"]["t"] == "Reading https://example.com/x", g["g7"])
    check("edit_file asked (changes mode) and is a card with the file", seen and seen[0]["title"] == "Edit a file" and seen[0]["body"] == "/tmp/proj/a.py", seen)
    check("results ride on the step: done + output, like Claude", g["g1"].get("done") and g["g1"].get("out") == "result of grep" and not g["g1"].get("err"), g["g1"])
    check("unknown tool: readable title + its input, failed with its error", g["g9"].get("t") == "Using mystery tool frobnicate" and g["g9"].get("err") and g["g9"].get("out") == "boom", g["g9"])
    check("reads never asked in the default mode", not any(a.get("title") in ("Read a file", "Search files") for a in seen), seen)

    # one approval policy (Settings > AI > Ask before)
    setup(approvals="everything"); seen = []; answerer("allow", seen, True); post(tok, "mockask:x", "steps"); tl = last()["timeline"]
    check("everything: reads and searches ask too", sum(1 for s in tl if s["k"] == "card") >= 7, [s["k"] for s in tl])
    setup(approvals="risky"); seen = []; answerer("allow", seen); post(tok, "mockask:x", "steps"); tl = last()["timeline"]
    check("risky: edits and plain commands run without a card", not any(s["k"] == "card" for s in tl) and not seen, seen)
    seen = []; answerer("allow", seen); post(tok, "mock:fast", "danger")
    check("risky: the destructive list still asks", seen and "rm -r" in seen[0]["body"], seen)
    setup(approvals="never"); seen = []; answerer("allow", seen); post(tok, "mock:fast", "danger"); tl = last()["timeline"]
    check("never: nothing asks, not even the destructive list", not seen and not any(s["k"] == "card" for s in tl), (seen, tl))
    setup(approvals="changes"); seen = []; answerer("allow", seen, True); post(tok, "mockask:x", "steps"); tl = last()["timeline"]
    check("changes: reads auto-allowed, only the edit asks", len(seen) == 1 and seen[0]["title"] == "Edit a file" and sum(1 for s in tl if s["k"] == "card") == 1, (seen, [s["k"] for s in tl]))
    check("the approval card names the lab", seen and seen[0].get("lab") == "mockask" and seen[0].get("labName") == "MockAsk", seen)
    setup()

    # who answers is in live.json before anything else of the turn
    res = {}
    t = threading.Thread(target=lambda: res.update(post(tok, "mock2:x", "slow")), daemon=True); t.start(); time.sleep(1.0)
    lv = json.loads((HOME / ".cache/panacea-claude/live.json").read_text())
    check("live.json carries lab/labName/model while the turn runs", lv.get("busy") and lv.get("lab") == "mock2" and lv.get("labName") == "Mock2" and lv.get("model") == "x", {k: lv.get(k) for k in ("busy", "lab", "labName", "model")})
    json.load(urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/interrupt", data=b"{}", headers={"Authorization": "Bearer " + tok}), timeout=10)); t.join(15)

    # credentials
    setup(first="key"); c = post(tok, "mock:fast", "hi")["choices"][0]["message"]["content"]
    check("key first: key passed as env to the agent", "key=yes" in c, c)
    setup(first="account"); c = post(tok, "mockauth:fast", "hi")["choices"][0]["message"]["content"]
    check("authenticate picks the account method", "authenticate oauth-personal" in (HOME / "auth.log").read_text(), (HOME / "auth.log").read_text())
    setup(first="key"); post(tok, "mockauth:fast", "hi")
    check("authenticate picks the key method in key mode", "authenticate gemini-api-key" in (HOME / "auth.log").read_text())
    setup()

    # errors
    r = post(tok, "mock2:x", "auth please"); e = last()["err"]
    check("error: signedOut", e and e["kind"] == "signedOut" and e["lab"] == "mock2", e)
    check("error text is plain", "signed out" in r["choices"][0]["message"]["content"] and "Error" not in r["choices"][0]["message"]["content"])
    post(tok, "mock2:x", "quota"); check("error: credits", last()["err"] and last()["err"]["kind"] == "credits", last()["err"])
    post(tok, "ghost:x", "hi"); check("error: notInstalled", last()["err"] and last()["err"]["kind"] == "notInstalled", last()["err"])
    post(tok, "mockcx:gpt", "auth"); check("codex: unauthorized -> signedOut", last()["err"] and last()["err"]["kind"] == "signedOut", last()["err"])
    # Mock with a dead key + account falls back to the other credential
    # codex
    r = post(tok, "mockcx:gpt-5", "hello codex"); c = r["choices"][0]["message"]["content"]
    check("codex app-server streams a reply", "Codex says: hello codex" in c, c)
    seen = []; answerer("allow", seen); r = post(tok, "mockcx:gpt-5", "cmd"); tl = last()["timeline"]
    check("codex approval card", seen and seen[0].get("lab") == "mockcx" and any(s["k"] == "card" and s["decision"] == "allow" for s in tl), (seen, tl))

    post(tok, "mockcx:gpt-5", "steps"); tl = last()["timeline"]
    w1 = next((x for x in tl if x.get("id") == "w1"), {}); f1 = next((x for x in tl if x.get("id") == "f1"), {})
    check("codex: webSearch/fileChange become WebSearch / Edit steps", w1.get("n") == "WebSearch" and w1["t"] == "Searching the web: qml tooltip"
          and f1.get("n") == "Edit" and f1["t"] == "Editing /tmp/proj/b.py" and "- old line" in f1["d"] and "+ new line" in f1["d"], (w1, f1))

    # skills
    c = post(tok, "mock:fast", "/tldr some long text")["choices"][0]["message"]["content"]
    check("prompt skill expands for a non-Claude model", "Summarise this" in c or "some long text" in c, c)
    setup(counselModels=["mock:a", "mock2:b"])
    c = post(tok, "mockload:s", "/counsel what is 2+2")["choices"][0]["message"]["content"]
    tl = last()["timeline"]
    check("counsel: panel rows for each model, then one synthesis", sum(1 for s in tl if s["k"] == "tool" and s["t"].startswith("Asking")) == 2 and "Echo[ml" in c, (tl, c))
    c = post(tok, "mock:fast", "/versus what is 2+2")["choices"][0]["message"]["content"]
    check("versus: both answers side by side", "## Mock (a)" in c and "## Mock2 (b)" in c and "Echo[mock2/b]" in c, c)
    setup()
    r = post(tok, "mock:fast", "/counsel")["choices"][0]["message"]["content"]
    check("usage line without arguments", r.startswith("Usage:"), r)
    cmds = json.loads((HOME / ".cache/panacea-claude/commands.json").read_text()) if (HOME / ".cache/panacea-claude/commands.json").exists() else None

    # the normaliser and the policy, directly
    sys.path.insert(0, str(REPO)); import providers as PP
    n = PP.normalize_call
    check("find / -delete marked execute is a command, never a search", n("execute", "find / -delete", {}) == ("Bash", {"command": "find / -delete", "description": ""}), n("execute", "find / -delete", {}))
    check("read kind + locations gives the file", n("read", "Read file", {}, [{"path": "/a/b.py"}]) == ("Read", {"file_path": "/a/b.py"}), n("read", "Read file", {}, [{"path": "/a/b.py"}]))
    check("think and plan calls are not steps", n("think", "think", {}) is None and n("other", "todo_write", {"todos": []}) is None)
    am = PP._am()
    check("python heredoc that only reads needs no card; one that writes does", am.risk("Bash", {"command": "python3 - << 'PY'\nimport json\nprint(json.load(open('/x')))\nPY"}) == "read"
          and am.risk("Bash", {"command": "python3 - << 'PY'\nopen('/x','w').write('1')\nPY"}) == "change")
    check("compound command with a destructive part is destructive", am.risk("Bash", {"command": "cd /tmp && rm -rf x"}) == "danger")


    # ---------------------------------------------------------------- v87 additions
    sys.path.insert(0, str(REPO)); import providers as PP    # (also imported again further down)

    # 1. OpenAI model names (bin/panacea-ai pretty_model)
    import importlib.machinery, importlib.util
    _l = importlib.machinery.SourceFileLoader("panacea_ai_cli", str(REPO / "bin/panacea-ai"))
    _sp = importlib.util.spec_from_loader("panacea_ai_cli", _l); PA = importlib.util.module_from_spec(_sp); _l.exec_module(PA)
    names = {"gpt-5.1-codex": "GPT-5.1 Codex", "gpt-5.1-codex-max": "GPT-5.1 Codex Max", "gpt-5.1-codex-mini": "GPT-5.1 Codex Mini",
             "gpt-5": "GPT-5", "gpt-5-mini": "GPT-5 mini", "gpt-5-nano": "GPT-5 nano", "gpt-4.1-mini": "GPT-4.1 mini", "gpt-4o": "GPT-4o",
             "o3": "o3", "o4-mini": "o4 mini", "o3-pro": "o3 pro", "codex-mini-latest": "Codex Mini", "gpt-5-codex": "GPT-5 Codex",
             "gpt-5.2-pro": "GPT-5.2 pro", "gpt-oss-120b": "gpt-oss 120b", "openai/gpt-5.1": "GPT-5.1",
             "gpt-5-2025-08-07": "GPT-5", "claude-opus-5-5": "Opus 5.5", "gemini-2.5-pro": "Gemini 2.5 Pro", "grok-4.7-build-fast": "Grok 4.7 Build Fast"}
    bad = {k: PA.pretty_model("openai", k) for k, v in names.items() if PA.pretty_model("openai", k) != v}
    check("pretty_model: clean OpenAI names (and the other labs unchanged)", not bad, bad)

    # 4. error classification (every kind), then through the bridge
    cl = PP.classify
    cases = [("HTTP 429 Too Many Requests: rate limit exceeded", "rateLimited"), ("Resource exhausted (429)", "rateLimited"),
             ("Quota exceeded: out of credits", "credits"), ("Credit balance is too low", "credits"), ("insufficient_quota", "credits"),
             ("You've hit your limit", "credits"),
             ("The model `gpt-9` does not exist", "modelUnavailable"), ("Model not available on your plan", "modelUnavailable"),
             ("There's an issue with the selected model (x). It may not exist or you may not have access to it.", "modelUnavailable"),
             ("prompt is too long: 250000 tokens", "contextTooLong"), ("maximum context length is 8192 tokens", "contextTooLong"),
             ("context_length_exceeded", "contextTooLong"),
             ("OAuth token has expired", "authExpired"), ("refresh token invalid_grant", "authExpired"), ("HTTP 403 Forbidden", "authExpired"),
             ("Authentication required", "signedOut"), ("Not logged in. Please run /login", "signedOut"),
             ("ENOTFOUND api.x.ai", "offline"), ("fetch failed", "offline"),
             ("request timed out after 60s", "timeout"), ("deadline exceeded", "timeout"),
             ("spawn gemini ENOENT", "notInstalled"), ("process ended: panic: boom", "crashed"), ("no output from claude", "crashed"),
             ("invalid JSON: unexpected token in protocol stream", "crashed"), ("something odd", "other")]
    bad = {t: (cl(t, "account"), k) for t, k in cases if cl(t, "account") != k}
    check("classify: all kinds (%d messages)" % len(cases), not bad, bad)
    check("classify: key mode turns 401/403/invalid key into badKey", cl("Invalid API key", "key") == "badKey" and cl("Invalid API key", "account") == "signedOut" and cl("HTTP 401 Unauthorized", "key") == "badKey" and cl("403 Forbidden", "key") == "badKey" and cl("401", "account") == "signedOut")
    check("every kind has a plain sentence", all(PP.sentence(k, "grok") for k in PP.KINDS if k != "other") and "Grok is rate limited" in PP.sentence("rateLimited", "grok"))
    for word, kind in (("ratelimit", "rateLimited"), ("ctxlong", "contextTooLong"), ("nomodel", "modelUnavailable"), ("tokenexp", "authExpired"), ("tooslow", "timeout"), ("crash", "crashed")):
        r = post(tok, "mock2:x", word); e = last()["err"]
        check("bridge meta err.code for an ACP agent: " + word, e and e["code"] == kind and e["kind"] == kind and e["lab"] == "mock2" and e["labName"] == "Mock2"
              and r["panacea"]["err"]["code"] == kind, e)
    check("error reply text is one plain sentence", "Mock2 is rate limited" in post(tok, "mock2:x", "ratelimit")["choices"][0]["message"]["content"])
    r = post(tok, "mockcx:gpt", "auth"); check("codex error info still maps", last()["err"]["code"] == "signedOut")

    # Claude errors, through a stand-in claude CLI
    r = post(tok, "opus", "hello"); c = r["choices"][0]["message"]["content"]
    check("claude stand-in answers", "ok from fake claude" in c and last()["err"] is None, c)
    for text, kind in (("API Error: 429 rate limit exceeded", "rateLimited"), ("Prompt is too long", "contextTooLong"),
                       ("There's an issue with the selected model (opus-9). It may not exist or you may not have access to it.", "modelUnavailable"),
                       ("OAuth token has expired", "authExpired"), ("Credit balance is too low", "credits")):
        post(tok, "opus", "FAIL: " + text); e = last()["err"]
        check("claude error -> %s" % kind, e and e["code"] == kind and e["lab"] == "claude" and e["labName"] == "Claude", e)
    saved = HOME / ".local/bin/claude"; saved.rename(HOME / ".local/bin/claude.off")
    post(tok, "opus", "hello"); e = last()["err"]
    check("claude CLI missing -> notInstalled", e and e["code"] == "notInstalled", e)
    (HOME / ".local/bin/claude.off").rename(saved)

    # 5. CONTEXT.md: one shared brief, once per run, Claude and the other labs
    post(tok, "opus", "second hello")
    argv = json.loads((HOME / "claude-argv.json").read_text())
    sysprompt = argv[argv.index("--append-system-prompt") + 1]
    check("claude gets the shared brief exactly once", sysprompt.count("one of several AI models") == 1 and sysprompt.count("pkexec") >= 1
          and sysprompt.count("## Skills") == 1 and "This turn you are Claude (opus)." in sysprompt and "<!--" not in sysprompt, sysprompt[:300])
    check("the brief says what the old SYSTEM said (renders, links, approvals, pkexec, journal)", all(x in sysprompt for x in
          ("Markdown", "inline code", "Allow/Deny", "pkexec", "journal", "/counsel", "/versus", "/second-opinion", "/tldr", "/eli5", "Switched to", "prefs `approvals`")), "")
    check("no second copy of the old rules from notebook()", sysprompt.count("pkexec") == (REPO / "assets/CONTEXT.md").read_text().count("pkexec") and sysprompt.count("Allow/Deny") == 1, sysprompt.count("pkexec"))
    w(".config/panacea-ai/CONTEXT.md", "<!-- hidden -->\nMy own brief: be terse.\n")
    post(tok, "opus", "third hello")
    sysprompt = json.loads((HOME / "claude-argv.json").read_text()); sysprompt = sysprompt[sysprompt.index("--append-system-prompt") + 1]
    check("an edited ~/.config/panacea-ai/CONTEXT.md replaces the default (comments stripped)", "My own brief: be terse." in sysprompt and "one of several AI models" not in sysprompt and "hidden" not in sysprompt, sysprompt[:200])
    (HOME / ".config/panacea-ai/CONTEXT.md").unlink()
    c = post(tok, "mock2:z", "brief check")["choices"][0]["message"]["content"]       # another lab answered last: a fresh brief goes in
    check("a lab's turn carries the brief in <instructions>, once", "fresh=yes" in c, c)
    lines = (REPO / "assets/CONTEXT.md").read_text().count("\n")
    check("shipped CONTEXT.md is compact (%d lines)" % lines, 20 < lines < 150)

    # 3. Copilot: MCP servers handed over the way its CLI takes them
    cfg = json.loads(PP.mcp_config_json([{"name": "panacea-notebook", "command": "/usr/bin/python3", "args": ["-I", "/x/notebook-mcp.py"], "env": []},
                                         {"name": "claudezilla", "command": "/usr/bin/node", "args": ["/x/server.js", "--tools", "all"], "env": [{"name": "A", "value": "1"}]}]))
    check("copilot mcp config shape (type local, command, args, env dict, tools)", cfg == {"mcpServers": {
        "panacea-notebook": {"type": "local", "command": "/usr/bin/python3", "args": ["-I", "/x/notebook-mcp.py"], "env": {}, "tools": ["*"]},
        "claudezilla": {"type": "local", "command": "/usr/bin/node", "args": ["/x/server.js", "--tools", "all"], "env": {"A": "1"}, "tools": ["*"]}}}, cfg)
    check("copilot's lab spec uses --additional-mcp-config", PP.LABS["copilot"].get("mcpFlag") == "--additional-mcp-config")
    post(tok, "mockflag:x", "hi")
    flog = (HOME / "flag.log").read_text()
    argv_line = json.loads(next(l for l in flog.splitlines() if l.startswith("argv "))[5:])
    check("agent started with --mcp-json <json> carrying the notebook server", "--mcp-json" in argv_line and "panacea-notebook" in json.loads(argv_line[argv_line.index("--mcp-json") + 1])["mcpServers"], argv_line)
    check("and session/new got no duplicate mcpServers", 'session/new mcpServers=[]' in flog, flog)

    # 2. OpenRouter
    OR_SEEN.clear()
    r = post(tok, "mockor:acme/model-1", "hello router"); c = r["choices"][0]["message"]["content"]
    a0, b0 = OR_SEEN[0]
    check("openrouter: streamed text reply, model id passed through, brief as system message", c.startswith("Echo[or/acme/model-1] sys=yes") and "tools=" in c, c)
    check("openrouter: the shared brief is the system message, once", b0["messages"][0]["role"] == "system" and b0["messages"][0]["content"].count("one of several AI models") == 1
          and "This turn you are MockRouter (acme/model-1)." in b0["messages"][0]["content"], b0["messages"][0]["content"][:200])
    check("openrouter: bearer key from the keyring, stream on", a0 == "Bearer sk-test-fake-key" and b0.get("stream") is True, (a0, {k: v for k, v in b0.items() if k != "messages"}))
    check("openrouter: tools offered from the MCP servers", any(t["function"]["name"].endswith("notebook_read") for t in b0.get("tools") or []), [t["function"]["name"] for t in b0.get("tools") or []])
    check("openrouter: live.last carries lab + model", last()["lab"] == "mockor" and last()["labName"] == "MockRouter" and last()["model"] == "acme/model-1" and last()["err"] is None, last())
    r = post(tok, "mockor:acme/model-1", "again"); c2 = r["choices"][0]["message"]["content"]
    check("openrouter: history kept between turns (resumed, no new brief)", "hist=4" in c2 and "sys=yes" in c2, c2)
    r = post(tok, "mockor:acme/model-1", "notebook please"); c3 = r["choices"][0]["message"]["content"]; tl = last()["timeline"]
    check("openrouter: tool call runs the MCP tool (notebook_read) and the model sees the result", c3.startswith("Notebook says:") and "Island notebook" in c3, c3)
    check("openrouter: the tool shows as a finished step, no card for a notebook tool", any(s["k"] == "tool" and s.get("done") and not s.get("err") for s in tl) and not any(s["k"] == "card" for s in tl), tl)
    for word, kind in (("ratelimit", "rateLimited"), ("nomodel", "modelUnavailable"), ("toolong", "contextTooLong"), ("badkey", "badKey"), ("nocredit", "credits")):
        post(tok, "mockor:acme/model-1", word); e = last()["err"]
        check("openrouter HTTP error -> %s" % kind, e and e["code"] == kind and e["lab"] == "mockor", e)
    OR_SEEN.clear(); t0 = PP.make("mockor").ask_once("quick question", "acme/m", "be brief")
    check("openrouter ask_once (co-op sub-turn): no tools, own system prompt", t0.startswith("Echo[or/acme/m] sys=yes") and "tools=0" in t0 and not OR_SEEN[0][1].get("tools"), t0)
    setup(counselModels=["mockor:a", "mock2:b"])
    c = post(tok, "mock:fast", "/versus what is 2+2")["choices"][0]["message"]["content"]
    check("openrouter joins co-op panels", "## MockRouter (a)" in c and "Echo[or/a]" in c, c)
    setup()
    check("openrouter lab is listed by the real credentials()", PP.credentials("mockor") == ["key"])

    # stop
    res = {}
    t = threading.Thread(target=lambda: res.update(post(tok, "mock:fast", "slow")), daemon=True); t.start(); time.sleep(2.0)
    s = post(tok, "", "x", "/v1/interrupt") if False else json.load(urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/interrupt", data=b"{}", headers={"Authorization": "Bearer " + tok}), timeout=10))
    t.join(15)
    check("stop button cancels the agent", s.get("stopped") and "Stopped" in json.dumps(res), (s, res))
finally:
    proc.terminate()
    shutil.rmtree(HOME, ignore_errors=True) if not FAIL else print("kept", HOME)
print("\n%d failed" % len(FAIL) if FAIL else "\nall passed")
sys.exit(1 if FAIL else 0)
