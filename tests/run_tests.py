#!/usr/bin/env python3
"""End-to-end test of the multi-lab bridge against mock agents, in a throwaway HOME (never touches the real chat,
state, keyring or the owner's Claude). Run: python3 tests/run_tests.py"""
import json, os, pathlib, shutil, subprocess, sys, tempfile, threading, time, urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
HOME = pathlib.Path(tempfile.mkdtemp(prefix="panacea-bridge-test-"))
PORT = 47399
PY = sys.executable
FAIL = []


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
        "ghost": {"name": "Ghost", "kind": "acp", "cli": "no-such-cli-xyz", "argv": ["no-such-cli-xyz", "--acp"]},
    }
    w(".config/panacea-ai/providers.json", json.dumps(labs))
    w(".config/panacea-ai/prefs.json", json.dumps({"first": first, **prefs}))
    st = {k: {"account": {"signedIn": True}, "key": {"saved": k in ("mock", "mockauth")}} for k in labs}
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


w(".local/bin/notify-send", "#!/bin/sh\necho 1\nsleep 20\n", 0o755)        # no real notifications from the test
w(".local/bin/gdbus", "#!/bin/sh\nexit 0\n", 0o755)
w(".local/bin/secret-tool", "#!/bin/sh\necho sk-test-fake-key\n", 0o755)
setup()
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
