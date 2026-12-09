"""Providers for the island chat: one interface, one adapter per protocol.

  claude   Claude Code (`claude -p` stream-json). The streaming path stays in bridge.py (ask_claude) and is
           untouched; this module only adds ClaudeSub for one-shot sub-turns (co-op skills).
  acp      Agent Client Protocol (JSON-RPC over stdio): Gemini CLI, Copilot CLI, Grok, anything with an ACP mode,
           or any command listed in ~/.config/panacea-ai/providers.json.
  codex    `codex app-server` (JSON-RPC lite over stdio), as T3 Code drives Codex.
  openrouter  OpenRouter's OpenAI-compatible HTTP API (key only, no CLI): streamed text + tool calls through our MCP servers.

Every adapter speaks to the bridge through a Sink (what the chat shows: text, tool rows, plan, approval cards)
and fails with ProviderError(kind, lab), kind in KINDS (signedOut, badKey, credits, offline, notInstalled, rateLimited,
modelUnavailable, contextTooLong, crashed, timeout, authExpired, other).
Design notes and the T3 Code references: docs/PROVIDERS.md.
"""
import fnmatch, json, os, pathlib, re, shutil, subprocess, threading, time

HOME = pathlib.Path.home()
CONF = pathlib.Path(os.environ.get("PANACEA_AI_CONF") or HOME / ".config/panacea-ai")
PANACEA_AI = HOME / ".local/bin/panacea-ai"

# Ensure user-local CLIs (agy, claude, grok, copilot) are on PATH even when started early by systemd.
_path_parts = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
for _extra in (str(HOME / ".local/share/mise/shims"), str(HOME / ".local/bin")):
    if _extra not in _path_parts:
        _path_parts.insert(0, _extra)
os.environ["PATH"] = os.pathsep.join(_path_parts)

# lab -> how to run it. `kind` picks the adapter; `argv` is the agent's stdio mode; `keyenv` carries a key (only when
# the key, not the account, is in use). Override or add labs in ~/.config/panacea-ai/providers.json (same shape).
LABS = {
    "claude":  {"name": "Claude", "kind": "claude", "cli": "claude", "keyenv": ["ANTHROPIC_API_KEY"]},
    "openai":  {"name": "ChatGPT", "kind": "codex", "cli": "codex", "argv": ["codex", "app-server"],
                "keyenv": ["OPENAI_API_KEY", "CODEX_API_KEY"]},
    "gemini":  {"name": "Gemini", "kind": "acp", "cli": "gemini", "argv": ["gemini", "--experimental-acp"],
                "keyenv": ["GEMINI_API_KEY"]},
    "copilot": {"name": "GitHub Copilot", "kind": "acp", "cli": "copilot", "argv": ["copilot", "--acp"], "keyenv": [],
                "mcpFlag": "--additional-mcp-config"},   # Copilot takes its MCP servers as JSON on the command line (see mcp_config_json)
    "grok":    {"name": "Grok", "kind": "acp", "cli": "grok", "argv": ["grok", "agent", "stdio"],
                "keyenv": ["XAI_API_KEY", "GROK_API_KEY"]},
    # no CLI: the bridge itself talks to OpenRouter's OpenAI-compatible API with the key from the keyring (key only)
    "openrouter": {"name": "OpenRouter", "kind": "openrouter", "cli": None, "url": "https://openrouter.ai/api/v1",
                   "keyenv": ["OPENROUTER_API_KEY"]},
}


def labs():
    out = {k: dict(v) for k, v in LABS.items()}
    # Gemini 4 (Neon, Carbon, Hydrogen, and the rest of the plan) is served by the Antigravity CLI.
    # `gemini --experimental-acp` neither lists nor runs those models. An entry in providers.json still wins.
    if shutil.which("agy"):
        out["gemini"]["cli"] = "agy"
        out["gemini"]["argv"] = ["agy", "acp"]
    try:
        for k, v in json.loads((CONF / "providers.json").read_text()).items():
            out.setdefault(k, {}).update(v)
    except (OSError, ValueError, AttributeError):
        pass
    return out


def mcp_config_json(servers):
    """ACP-style server list [{name, command, args, env:[{name,value}]}] -> Copilot CLI's mcp-config shape (the value of
    `--additional-mcp-config`, which augments ~/.copilot/mcp-config.json for one session and touches no file):
    {"mcpServers": {name: {"type": "local", "command", "args", "env": {k: v}, "tools": ["*"]}}}"""
    out = {}
    for sv in servers or []:
        out[sv["name"]] = {"type": "local", "command": sv["command"], "args": list(sv.get("args") or []),
                           "env": {e["name"]: str(e["value"]) for e in sv.get("env") or [] if isinstance(e, dict) and "name" in e},
                           "tools": ["*"]}
    return json.dumps({"mcpServers": out}, ensure_ascii=False)


def split_model(m):
    """The island's model id -> (lab, model). A bare "opus" is Claude (what the chat always sent)."""
    m = (m or "").strip()
    if ":" in m:
        lab, mod = m.split(":", 1)
        if lab in labs():
            return lab, mod
    return "claude", m


def lab_name(lab):
    return labs().get(lab, {}).get("name") or lab.capitalize()


# ----------------------------------------------------------------- errors
class ProviderError(Exception):
    def __init__(self, kind, lab, detail=""):
        super().__init__(detail or kind)
        self.kind, self.lab, self.detail = kind, lab, str(detail)[:400]


KINDS = ("signedOut", "badKey", "credits", "offline", "notInstalled", "rateLimited", "modelUnavailable", "contextTooLong",
         "crashed", "timeout", "authExpired", "other")


def classify(text, mode="account", code=None):
    """An error message from a CLI/agent/API -> one of KINDS (the island shows a card per kind). Order matters: the most
    specific signals first (a context-length 400 or a missing model beats a generic 4xx), the vague ones (crash) last."""
    s = str(text or "").lower()
    if re.search(r"context.{0,24}(length|window|limit)|maximum context|prompt is too long|too many tokens|token limit|input is too long|"
                 r"exceeds? the (model|context|maximum)|context_length_exceeded|request too large|payload too large|\b413\b", s):
        return "contextTooLong"
    if re.search(r"model.{0,60}(not (found|available|supported|exist)|does not exist|unavailable|not allowed|may not exist|not have access|no access|not enabled)|"
                 r"(unknown|invalid|unsupported|unrecognized) model|model_not_found|no access to .{0,30}model|not available (on|in|for) your (plan|account|tier)|"
                 r"not (included )?in your (plan|subscription)|upgrade .{0,30}(plan|model)|no endpoints found", s):
        return "modelUnavailable"
    rate = re.search(r"rate.?limit|\b429\b|too many requests|resource.?exhausted|overloaded|\b529\b|per minute|requests per", s)
    if re.search(r"credit|billing|balance|quota|insufficient|usage.?limit|hit your limit|\b402\b|payment required", s) \
            and not (rate and re.search(r"per minute|retry (in|after)|try again|requests per", s)):
        return "credits"
    if rate:
        return "rateLimited"
    if re.search(r"invalid[ _-]?(api[ _-]?)?key|incorrect api key|api key (not valid|is invalid|invalid)|invalid_api_key|api_key_invalid", s) \
            or (mode == "key" and re.search(r"unauthori[sz]ed|\b40[13]\b|authenticat|permission.?denied|forbidden", s)):
        return "badKey" if mode == "key" else "signedOut"
    if re.search(r"token.{0,40}(expired|revoked|refresh)|refresh.?token|invalid_grant|session (ended|expired)|(credentials?|login|sign.?in) (has |have )?expired|"
                 r"expired.{0,20}(token|session|credentials?)|re-?authenticate|reauth|permission.?denied|forbidden|\b403\b", s):
        return "authExpired"
    if code == -32000 or re.search(r"not (logged|signed) in|unauthenticated|auth(entication)?[ _-]?required|login required|please (log|sign) ?in|"
                                   r"no credentials|\b401\b|unauthori[sz]ed|run .*(login|auth)|sign in|log in|oauth", s):
        return "signedOut"
    if re.search(r"enotfound|econnrefused|econnreset|network|offline|unreachable|fetch failed|getaddrinfo|\bdns\b|connection (failed|refused|reset)|"
                 r"httpconnectionfailed|responsestream|no route to host|ehostunreach|\b50[234]\b", s):
        return "offline"
    if re.search(r"timed out|timeout|etimedout|deadline exceeded|took too long|did not respond", s):
        return "timeout"
    if re.search(r"enoent|command not found|no such file or directory|is not installed|not installed", s):
        return "notInstalled"
    if re.search(r"process ended|exited|crash|segfault|sigsegv|sigkill|killed|panic|traceback|unhandled|protocol|invalid json|parse error|"
                 r"unexpected (end|token|eof)|internal error|no output from|\b500\b|broken pipe|-3260[0-3]\b", s):
        return "crashed"
    return "other"


def sentence(kind, lab):
    """The one plain sentence for a failed turn (the chat card has its own, shorter wording; this is the reply text / journal)."""
    n = lab_name(lab)
    return {"signedOut": f"{n} is signed out. Sign in again from Settings > AI.",
            "badKey": f"The {n} key was rejected. Check it in Settings > AI.",
            "credits": f"{n} is out of credits or over its limit.",
            "offline": f"{n} can't be reached. It works again when you're back online.",
            "notInstalled": f"{n} isn't installed. Install it from Settings > AI.",
            "rateLimited": f"{n} is rate limited. Wait a minute and try again.",
            "modelUnavailable": f"{n} doesn't offer that model on your plan. Pick another model.",
            "contextTooLong": f"This chat is too long for that {n} model. Switch to one with more room.",
            "crashed": f"{n} stopped unexpectedly. Try again.",
            "timeout": f"{n} took too long to answer. Try again.",
            "authExpired": f"{n}'s sign-in expired. Sign in again from Settings > AI."}.get(kind, "")


# ----------------------------------------------------------------- prefs, status, credentials
def prefs():
    try:
        return json.loads((CONF / "prefs.json").read_text())
    except (OSError, ValueError):
        return {}


def abilities():
    """What every model may do, from prefs.json (Settings > AI) and the island's own settings (web)."""
    p, ab = prefs(), (prefs().get("abilities") or {})
    pick = lambda *k: next((d[x] for d in (ab, p) for x in k if x in d), None)
    try:
        cfg = json.loads((HOME / ".config/panacea/settings.json").read_text())
    except (OSError, ValueError):
        cfg = {}
    web = pick("web")
    web = cfg.get("claudeBrowser", True) if web is None else web
    nb, pc, ask = pick("notebook"), pick("pc"), pick("askFirst", "pcAsk")
    return {"web": bool(web), "notebook": True if nb is None else bool(nb),
            "pc": True if pc is None else bool(pc), "askFirst": True if ask is None else bool(ask),
            "browserAsk": cfg.get("claudeBrowserAsk", "actions")}


def use_first():
    p = prefs()
    return "key" if (p.get("useFirst") or p.get("first")) == "key" else "account"


_ST = {"t": 0, "d": None}


def status(max_age=30):
    """panacea-ai status (cached): per lab installed / signed in / key saved."""
    if _ST["d"] is not None and time.time() - _ST["t"] < max_age:
        return _ST["d"]
    try:
        r = subprocess.run([str(PANACEA_AI), "status"], capture_output=True, text=True, timeout=25)
        _ST["d"] = (json.loads(r.stdout).get("labs") or {}) if r.returncode == 0 else {}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        _ST["d"] = {}
    _ST["t"] = time.time()
    return _ST["d"]


def key_of(lab):
    """The lab's key from the GNOME keyring; only ever handed to a child process as env."""
    try:
        r = subprocess.run(["secret-tool", "lookup", "service", "panacea-ai", "lab", lab],
                           capture_output=True, text=True, timeout=8)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def credentials(lab, spec=None):
    """-> ordered list of 'account' / 'key' to try, per prefs.useFirst and what is actually available.
    Raises ProviderError notInstalled / signedOut when there is nothing to try."""
    spec = spec or labs()[lab]
    cli = spec.get("cli")
    if cli and not shutil.which(cli):
        raise ProviderError("notInstalled", lab, f"{cli} not found")
    st = status().get(lab) or {}
    have = {"account": bool((st.get("account") or {}).get("signedIn")),
            "key": bool((st.get("key") or {}).get("saved")) and bool(spec.get("keyenv"))}
    order = ["key", "account"] if use_first() == "key" else ["account", "key"]
    order = [c for c in order if have[c]]
    if not order:
        st = status(max_age=0).get(lab) or {}
        have = {"account": bool((st.get("account") or {}).get("signedIn")),
                "key": bool((st.get("key") or {}).get("saved")) and bool(spec.get("keyenv"))}
        order = ["key", "account"] if use_first() == "key" else ["account", "key"]
        order = [c for c in order if have[c]]
    if not order:
        raise ProviderError("signedOut", lab, "no account or key")
    return order


def cred_env(lab, cred, spec=None):
    """Extra env for the child: the key only when the key is in use (never both: an env key beats the account)."""
    spec = spec or labs()[lab]
    env = {}
    if cred == "key":
        k = key_of(lab)
        if not k:
            for name in spec.get("keyenv") or []:
                if os.environ.get(name):
                    k = os.environ[name]
                    break
        if not k:
            raise ProviderError("badKey", lab, "key missing from the keyring")
        for name in spec.get("keyenv") or []:
            env[name] = k
    return env


def build_env(lab, cred, spec=None):
    """Full child env: strips inherited keyenv vars when using an account so env files (e.g. island-api) never hijack a subscription."""
    spec = spec or labs()[lab]
    env = {**os.environ, **(spec.get("env") or {})}
    if cred == "account":
        for name in spec.get("keyenv") or []:
            env.pop(name, None)
    else:
        env.update(cred_env(lab, cred, spec))
    return env


# ----------------------------------------------------------------- sinks
class NullSink:
    """For sub-turns (co-op skills): collects text, shows nothing, answers every approval with deny."""
    stopped = False
    def __init__(self):
        self.parts, self.cur = [], ""
    def say(self, t): self.cur = t
    def say_end(self):
        if self.cur: self.parts.append(self.cur)
        self.cur = ""
    def think(self, t): pass
    def tool(self, *a, **k): pass
    def tool_call(self, *a, **k): pass
    def tool_update(self, *a, **k): pass
    def tool_done(self, *a, **k): pass
    def plan(self, todos): pass
    def approve(self, name, inp, tuid="", why=""): return "deny"
    def text(self):
        self.say_end()
        return "\n\n".join(self.parts).strip()


# ----------------------------------------------------------------- JSON-RPC over stdio
class Rpc:
    """Newline-delimited JSON-RPC 2.0 over a child's stdio (header omitted for Codex's 'lite' dialect)."""
    def __init__(self, argv, env, cwd, lab, on_request, on_notify, header=True):
        self.lab, self.header, self.on_request, self.on_notify = lab, header, on_request, on_notify
        self.pending, self.nid, self.lock, self.dead = {}, 0, threading.Lock(), False
        self.err_tail = []
        try:
            self.proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, text=True, bufsize=1)
        except FileNotFoundError as e:
            raise ProviderError("notInstalled", lab, str(e))
        except OSError as e:
            raise ProviderError("other", lab, str(e))
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()

    def _send(self, obj):
        if self.header:
            obj = {"jsonrpc": "2.0", **obj}
        with self.lock:
            try:
                self.proc.stdin.write(json.dumps(obj) + "\n")
                self.proc.stdin.flush()
            except (OSError, ValueError):
                self.dead = True

    def _read_err(self):
        for line in self.proc.stderr:
            self.err_tail = (self.err_tail + [line.strip()])[-12:]

    def _read(self):
        for line in self.proc.stdout:
            try:
                m = json.loads(line)
            except ValueError:
                continue                                  # a banner or log line on stdout
            if not isinstance(m, dict):
                continue
            if "method" in m and "id" in m:               # the agent asks us something (permission...)
                threading.Thread(target=self._serve, args=(m,), daemon=True).start()
            elif "method" in m:
                try:
                    self.on_notify(m["method"], m.get("params") or {})
                except Exception:
                    pass
            elif "id" in m and m["id"] in self.pending:
                ev, box = self.pending[m["id"]]
                box.update(m)
                ev.set()
        self.dead = True
        for ev, box in list(self.pending.values()):       # the process ended: wake everyone
            box.setdefault("error", {"code": -1, "message": "process ended: " + " | ".join(self.err_tail[-4:])})
            ev.set()

    def _serve(self, m):
        try:
            res = self.on_request(m["method"], m.get("params") or {})
            self._send({"id": m["id"], "result": res if res is not None else {}})
        except Exception as e:
            self._send({"id": m["id"], "error": {"code": -32603, "message": str(e)}})

    def call(self, method, params, timeout=None):
        with self.lock:
            self.nid += 1
            rid = self.nid
        ev, box = threading.Event(), {}
        self.pending[rid] = (ev, box)
        self._send({"id": rid, "method": method, "params": params})
        if not ev.wait(timeout):
            self.pending.pop(rid, None)
            raise ProviderError("timeout", self.lab, f"{method} timed out")
        self.pending.pop(rid, None)
        if "error" in box:
            e = box["error"] or {}
            raise RpcError(e.get("code"), e.get("message") or "", e.get("data"))
        return box.get("result") or {}

    def notify(self, method, params=None):
        self._send({"method": method, **({"params": params} if params is not None else {})})

    def close(self):
        try:
            self.proc.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()


class RpcError(Exception):
    def __init__(self, code, message, data=None):
        super().__init__(message)
        self.code, self.message, self.data = code, message, data


def fail(lab, e, mode, stderr=""):
    """Any exception from an adapter -> a ProviderError of the right kind."""
    if isinstance(e, ProviderError):
        return e
    text = f"{getattr(e, 'message', e)} {json.dumps(getattr(e, 'data', '') or '')} {stderr}"
    return ProviderError(classify(text, mode, getattr(e, "code", None)), lab, str(getattr(e, "message", e)) or stderr)


# ----------------------------------------------------------------- one vocabulary: every lab's tool calls become Claude's
# The island renders Claude's steps (bridge.step_of: Read / Grep / Glob / Bash / Edit / Write / WebFetch / WebSearch ...
# with their input fields). ACP agents and Codex name and shape the same actions their own way (read_file{target_file},
# run_terminal_command{command}, kind=search ...), so every call is normalised here into (Claude tool name, input)
# and from then on it is rendered, labelled, approved and journaled exactly like a Claude call.
_READ = {"read", "read_file", "readfile", "read_text_file", "view", "view_file", "open_file", "cat", "read_many_files", "read_files"}
_GREP = {"grep", "grep_search", "search", "search_files", "search_file_content", "ripgrep", "rg", "code_search", "search_code",
         "codebase_search", "find_in_files", "text_search", "search_text"}
_GLOB = {"glob", "find", "find_files", "file_search", "find_file", "glob_files", "list_files_matching"}
_LS = {"list_dir", "ls", "list_directory", "list_files", "list", "read_dir", "readdir", "view_directory", "list_folder"}
_BASH = {"bash", "shell", "run_shell", "run_shell_command", "run_terminal_command", "run_command", "execute", "execute_command",
         "exec", "terminal", "run_terminal_cmd", "shell_command", "command", "run", "exec_command"}
_EDIT = {"edit", "edit_file", "search_replace", "str_replace", "replace", "str_replace_editor", "apply_patch", "apply_diff",
         "multi_edit", "multiedit", "patch", "replace_in_file", "edit_files", "update_file"}
_WRITE = {"write", "write_file", "create_file", "create", "write_new_file", "save_file", "write_to_file", "overwrite_file"}
_WSEARCH = {"web_search", "search_web", "internet_search", "google_search", "websearch", "search_the_web"}
_WFETCH = {"web_fetch", "fetch", "fetch_url", "browse", "open_url", "read_url", "webfetch", "web_browse", "fetch_web_page", "browse_page"}
_TODO = {"todo_write", "todowrite", "update_todo_list", "update_plan", "todo", "plan", "set_plan", "todo_list"}


def _pick(d, *keys):
    for k in keys:
        v = d.get(k)
        if v not in (None, "", [], {}):
            return v
    return ""


def _s(v):
    if isinstance(v, (list, tuple)):
        import shlex
        return shlex.join(str(x) for x in v)
    return "" if v is None else str(v)


def _path_of(inp, locs):
    p = _pick(inp, "target_file", "file_path", "filePath", "path", "file", "filename", "uri", "absolute_path", "target_notebook")
    if not p and locs:
        p = (locs[0] or {}).get("path", "") if isinstance(locs[0], dict) else ""
    return _s(p).removeprefix("file://")


def _tool_keys(*names):
    out = []
    for n in names:
        k = re.sub(r"[^a-z0-9]+", "_", str(n or "").lower()).strip("_")
        if k:
            out += [k, k.split("_")[0]]
    return out


def _diff_of(content):
    for c in content or []:
        if isinstance(c, dict) and c.get("type") == "diff":
            return c
    return None


def normalize_call(kind, title, inp, locs=None, content=None, name=""):
    """An ACP / Codex tool call -> (Claude tool name, Claude-shaped input), or None for calls the chat does not show
    (thinking, plan updates: those become the thinking line / the plan)."""
    inp = inp if isinstance(inp, dict) else {}
    kind, title = (kind or "other").lower(), str(title or "").strip()
    path = _path_of(inp, locs)
    first = title.split(" ", 1)[0] if title else ""
    rest = title.split(" ", 1)[1].strip() if " " in title else ""
    nm = ""
    # a call the agent marked as a command / edit / delete / move is that, whatever its title says ("find / -delete" is not a search)
    keys = _tool_keys(name) if kind in ("execute", "edit", "delete", "move") else _tool_keys(name, title, first)
    for k in keys:
        for names, tool in ((_TODO, "TodoWrite"), (_READ, "Read"), (_GREP, "Grep"), (_GLOB, "Glob"), (_LS, "ls"), (_BASH, "Bash"),
                            (_EDIT, "Edit"), (_WRITE, "Write"), (_WSEARCH, "WebSearch"), (_WFETCH, "WebFetch")):
            if k in names:
                nm = tool
                break
        if nm:
            break
    if nm in ("Read", "Grep", "Glob", "ls", "WebFetch", "WebSearch") and (_pick(inp, "command", "cmd") or kind == "execute"):
        nm = "Bash"                                         # something that carries a command is a command
    if kind == "execute" and nm in ("Edit", "Write"):
        nm = "Bash"
    m = re.search(r"firefox_(\w+)", f"{name} {title}")
    if m:                                                   # the browser tools keep Claude's own names (their step words exist)
        return "mcp__claudezilla__firefox_" + m.group(1), inp
    if not nm:
        nm = {"read": "Read", "search": "Grep" if _pick(inp, "pattern", "query", "regex", "search") else "Glob", "execute": "Bash",
              "edit": "Edit", "delete": "rm", "move": "mv", "think": "think",
              "fetch": "WebSearch" if _pick(inp, "query") and not _pick(inp, "url", "uri") else "WebFetch"}.get(kind, "")
    if nm in ("think", "TodoWrite"):
        return None
    if nm == "Read":
        out = {"file_path": path or rest}
        for k in ("offset", "limit"):
            if inp.get(k) is not None:
                out[k] = inp[k]
        return "Read", out
    if nm == "Grep":
        pat = _s(_pick(inp, "pattern", "query", "regex", "search", "search_term", "q", "text")) or rest
        out = {"pattern": pat}
        pth = _s(_pick(inp, "path", "directory", "dir", "target_directory", "search_path", "root")) or (path if path and path != pat else "")
        if pth:
            out["path"] = pth
        if inp.get("glob") or inp.get("include"):
            out["glob"] = _s(inp.get("glob") or inp.get("include"))
        return "Grep", out
    if nm == "Glob":
        out = {"pattern": _s(_pick(inp, "pattern", "glob", "glob_pattern", "query", "name", "file_pattern")) or rest}
        pth = _s(_pick(inp, "path", "directory", "dir", "target_directory", "root"))
        if pth:
            out["path"] = pth
        return "Glob", out
    if nm == "ls":
        pth = _s(_pick(inp, "path", "directory", "dir", "target_directory", "folder")) or path or rest or "."
        return "Bash", {"command": "ls " + pth, "description": ""}
    if nm == "Bash":
        cmd = _s(_pick(inp, "command", "cmd", "script", "shell_command", "commandLine")) or (title if kind == "execute" else "") or rest
        return "Bash", {"command": cmd, "description": _s(inp.get("description") or inp.get("explanation") or "")}
    if nm in ("Edit", "Write"):
        d = _diff_of(content)
        fp = path or (d or {}).get("path", "") or rest
        old = _s(_pick(inp, "old_string", "old_str", "oldText", "old", "search", "target_string", "old_text")) or (d or {}).get("oldText") or ""
        new = _s(_pick(inp, "new_string", "new_str", "newText", "new", "replace", "replacement", "new_text")) or (d or {}).get("newText") or ""
        body = _s(_pick(inp, "content", "contents", "file_text", "new_content", "text"))
        if nm == "Write" or (not old and (body or (d and not (d or {}).get("oldText")))):
            return "Write", {"file_path": fp, "content": body or new}
        return "Edit", {"file_path": fp, "old_string": old, "new_string": new}
    if nm == "rm":
        return "Bash", {"command": "rm " + (path or rest or title), "description": ""}
    if nm == "mv":
        src = _s(_pick(inp, "source", "from", "src", "old_path", "path", "file_path")) or path
        dst = _s(_pick(inp, "destination", "to", "dst", "new_path", "target"))
        return "Bash", {"command": ("mv %s %s" % (src, dst)).strip(), "description": ""}
    if nm == "WebSearch":
        return "WebSearch", {"query": _s(_pick(inp, "query", "q", "search_term", "searchTerm", "text")) or rest or title}
    if nm == "WebFetch":
        out = {"url": _s(_pick(inp, "url", "uri", "link")) or rest}
        if inp.get("prompt"):
            out["prompt"] = _s(inp["prompt"])
        return "WebFetch", out
    return (name or title or "tool")[:80], inp          # unknown: the bridge words it from the title + the most relevant field


def codex_call(item):
    """A Codex thread item (commandExecution, fileChange, webSearch, mcpToolCall ...) -> (Claude name, input) or None."""
    t = item.get("type")
    if t == "commandExecution":
        return "Bash", {"command": _s(item.get("command")), "description": ""}
    if t == "fileChange":
        ch = item.get("changes")
        ch = [dict(v, path=k) if isinstance(v, dict) else {"path": k} for k, v in ch.items()] if isinstance(ch, dict) else [c for c in ch or [] if isinstance(c, dict)]
        c0 = ch[0] if ch else {}
        kd = c0.get("kind")
        kd = kd.get("type") if isinstance(kd, dict) else kd
        fp = str(c0.get("path") or "") + (" (+%d more)" % (len(ch) - 1) if len(ch) > 1 else "")
        diff = str(c0.get("diff") or "")
        if kd == "delete":
            return "Bash", {"command": "rm " + fp, "description": ""}
        if kd == "add":
            return "Write", {"file_path": fp, "content": diff}
        minus = "\n".join(l[1:] for l in diff.splitlines() if l.startswith("-") and not l.startswith("---"))
        plus = "\n".join(l[1:] for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++"))
        return "Edit", {"file_path": fp, "old_string": minus, "new_string": plus}
    if t == "webSearch":
        return "WebSearch", {"query": _s(item.get("query") or (item.get("action") or {}).get("query"))}
    if t in ("mcpToolCall", "dynamicToolCall"):
        tool = str(item.get("tool") or "a tool")
        srv = str(item.get("server") or "")
        return normalize_call("other", tool, item.get("arguments") if isinstance(item.get("arguments"), dict) else {}, name=(("mcp__%s__" % srv) if srv else "") + tool)
    return None


# ----------------------------------------------------------------- the approval policy (one for every model)
def _am():
    import importlib.util, sys
    if "approve_mcp" not in sys.modules:
        sp = importlib.util.spec_from_file_location("approve_mcp", pathlib.Path(__file__).resolve().parent / "approve-mcp.py")
        mod = importlib.util.module_from_spec(sp)
        sys.modules["approve_mcp"] = mod
        sp.loader.exec_module(mod)
    return sys.modules["approve_mcp"]


def policy(ab, name, inp, mcp_tool=""):
    """What to do with a permission request for a call already in Claude's vocabulary: 'allow' | 'deny' | 'ask'.
    Settings > AI decides (approve-mcp.needs_card: everything / changes / risky / never); the abilities switches still
    apply first: no PC actions = refuse anything that changes things, notebook off = refuse it, web off = no browser."""
    am = _am()
    t = (name or "") + " " + (mcp_tool or "")
    if "notebook_" in t or "journal_" in t:
        return "allow" if ab["notebook"] else "deny"
    mode = am.approvals_mode()
    if "firefox_" in t or "claudezilla" in t:
        if not ab["web"]:
            return "deny"
        if mode == "never":
            return "allow"
        act = re.sub(r".*firefox_", "", t.strip()).split()[0] if "firefox_" in t else ""
        bmode = ab.get("browserAsk", "actions")
        reads = ("get_", "find", "screenshot", "scroll", "wait_for", "diagnose", "loop_status", "diff_", "activate")
        return "allow" if bmode == "none" or (bmode == "actions" and act.startswith(reads)) else "ask"
    risk = am.risk(name, inp)
    if risk != "read" and not ab["pc"]:
        return "deny"
    return "ask" if am.needs_card(name, inp, mode) else "allow"


def describe_call(kind, title, inp, locs=None, content=None, name=""):
    """-> (Claude tool name, input) for approval cards; unknown tools get a generic title and their raw input."""
    r = normalize_call(kind, title, inp, locs, content, name)
    return r if r else ((title or "tool"), inp if isinstance(inp, dict) else {})


# ----------------------------------------------------------------- ACP
class AcpProvider:
    """Agent Client Protocol: initialize, [authenticate], session/new | session/load, session/prompt with streamed
    session/update notifications and session/request_permission requests. One process per turn; the session id is
    kept by the bridge and reloaded with session/load when the agent offers it."""
    def __init__(self, lab, spec, cred="account"):
        self.lab, self.spec, self.cred, self.rpc, self.sid = lab, spec, cred, None, None
        self.sink, self.ab, self.cancelled, self.loading = None, abilities(), False, False
        self.seg, self.tools, self.model = "", {}, ""
        self.last_flush = 0.0

    # --- callbacks from the agent
    def _notify(self, method, p):
        if method != "session/update" or self.loading:     # session/load replays history: ignore it
            return
        u = p.get("update") or {}
        k = u.get("sessionUpdate")
        sink = self.sink
        if k == "agent_message_chunk":
            c = u.get("content") or {}
            if c.get("type") == "text":
                tx = c.get("text", "")
                self.nchunk = getattr(self, "nchunk", 0) + 1
                if len(tx) > len(self.seg) >= 2 and tx.startswith(self.seg) and (self.nchunk == 2 or getattr(self, "cumul", False)):
                    self.cumul = True
                    self.seg = tx                          # a cumulative snapshot, not a delta
                elif getattr(self, "cumul", False) and self.seg.startswith(tx):
                    pass                                   # an older snapshot arriving again
                elif not (len(tx) >= 8 and self.seg.endswith(tx)):
                    self.seg += tx                         # (a re-sent tail is dropped)
                now = time.time()
                if now - self.last_flush > 0.12:
                    self.last_flush = now
                    sink.say(self.seg)
        elif k == "agent_thought_chunk":
            c = u.get("content") or {}
            if c.get("type") == "text":
                self.think = getattr(self, "think", "") + c.get("text", "")
                sink.think(self.think)
        elif k in ("tool_call", "tool_call_update"):
            self._tool(u, k == "tool_call")
        elif k == "plan":
            todos = [{"t": str(e.get("content", ""))[:200], "a": str(e.get("content", ""))[:200],
                      "s": {"in_progress": "in_progress", "completed": "completed"}.get(e.get("status"), "pending")}
                     for e in u.get("entries") or [] if isinstance(e, dict)][:12]
            sink.plan(todos)

    def _tool(self, u, new):
        """A tool call (or its update): normalised into Claude's name + input and shown as a Claude-shaped step."""
        tid = u.get("toolCallId", "")
        t = self.tools.setdefault(tid, {"kind": "other", "title": "", "inp": {}, "locs": [], "content": [], "shown": False, "name": ""})
        if u.get("kind"):
            t["kind"] = u["kind"]
        if u.get("title"):
            t["title"] = u["title"]
        if isinstance(u.get("rawInput"), dict) and u["rawInput"]:
            t["inp"] = u["rawInput"]
        if u.get("locations"):
            t["locs"] = u["locations"]
        if isinstance(u.get("content"), list):
            diffs = [c for c in u["content"] if isinstance(c, dict) and c.get("type") == "diff"]
            if diffs:
                t["content"] = diffs
        meta = u.get("_meta") if isinstance(u.get("_meta"), dict) else {}
        t["name"] = str(meta.get("toolName") or meta.get("tool_name") or u.get("toolName") or u.get("name") or t["name"] or "")
        norm = normalize_call(t["kind"], t["title"], t["inp"], t["locs"], t["content"], t["name"])
        t["norm"] = norm
        if norm is not None:
            if not t["shown"]:
                self._flush()
                t["shown"] = True
                self.sink.tool_call(tid, norm[0], norm[1], t["title"])
            elif not new:
                self.sink.tool_update(tid, norm[0], norm[1], t["title"])
        self._done_if(u)

    def _done_if(self, u):
        st = u.get("status")
        if st in ("completed", "failed"):
            out = ""
            for c in u.get("content") or []:
                x = c.get("content") if isinstance(c, dict) else None
                if isinstance(x, dict) and x.get("type") == "text":
                    out += x.get("text", "")
            if not out and u.get("rawOutput") is not None:
                out = json.dumps(u["rawOutput"], ensure_ascii=False)
            self.sink.tool_done(u.get("toolCallId", ""), out[:800], st == "failed")

    def _flush(self):
        if self.seg.strip():
            self.sink.say(self.seg)
            self.sink.say_end()
            self.final_parts.append(self.seg)
        self.seg = ""
        self.think = ""
        self.nchunk, self.cumul = 0, False

    def _request(self, method, p):
        if method == "session/request_permission":
            return self._permission(p)
        raise RpcError(-32601, "not supported: " + method)

    def _permission(self, p):
        tc = p.get("toolCall") or {}
        opts = p.get("options") or []
        pick = lambda *kinds: next((o["optionId"] for k in kinds for o in opts if o.get("kind") == k), None)
        allow, deny = pick("allow_once", "allow_always"), pick("reject_once", "reject_always")
        tid = tc.get("toolCallId", "")
        if tc.get("title") or tc.get("rawInput") or tc.get("kind"):      # the request may carry fresher detail than the tool_call
            self._tool({**tc, "toolCallId": tid}, tid not in self.tools)
        known = self.tools.get(tid, {})
        norm = known.get("norm") or normalize_call(known.get("kind"), known.get("title"), known.get("inp"), known.get("locs"), known.get("content"), known.get("name"))
        name, call = norm if norm else describe_call(known.get("kind") or "other", known.get("title") or "", known.get("inp") or {})
        verdict = policy(self.ab, name, call)
        if verdict == "ask":
            r = self.sink.approve(name, call, tid, known.get("title") or "")
            verdict = "allow" if r == "allow" else "deny"
        if self.cancelled or self.sink.stopped:
            return {"outcome": {"outcome": "cancelled"}}
        oid = allow if verdict == "allow" else deny
        if oid is None:
            return {"outcome": {"outcome": "cancelled"}}
        return {"outcome": {"outcome": "selected", "optionId": oid}}

    # --- a turn
    def run_turn(self, prompt, model, sess, sink, mcp=None, cwd=None):
        """-> (reply, session_id). Raises ProviderError."""
        self.sink, self.model, self.final_parts, self.think = sink, model, [], ""
        env = build_env(self.lab, self.cred, self.spec)
        try:
            argv, servers = list(self.spec["argv"]), mcp or []
            if self.spec.get("mcpFlag") and servers:
                # this CLI wants its MCP servers on the command line (Copilot: --additional-mcp-config <json>), not in session/new
                argv += [self.spec["mcpFlag"], mcp_config_json(servers)]
                servers = []
            self.rpc = Rpc(argv, env, str(cwd or HOME), self.lab, self._request, self._notify)
            ini = self.rpc.call("initialize", {"protocolVersion": 1, "clientCapabilities": {
                "fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
                "clientInfo": {"name": "panacea-island", "title": "Panacea island chat", "version": "1"}}, timeout=45)
            methods = ini.get("authMethods") or []
            if methods:
                self._authenticate(methods)
            can_load = bool((ini.get("agentCapabilities") or {}).get("loadSession"))
            sid, fresh = None, True
            if sess and can_load:
                self.loading = True
                try:
                    self.rpc.call("session/load", {"sessionId": sess, "cwd": str(cwd or HOME), "mcpServers": servers}, timeout=60)
                    sid, fresh = sess, False
                except RpcError:
                    sid = None
                finally:
                    time.sleep(0.15)                       # let the replayed history drain
                    self.loading = False
            if sid is None:
                r = self.rpc.call("session/new", {"cwd": str(cwd or HOME), "mcpServers": servers}, timeout=60)
                sid = r.get("sessionId")
            self.sid = sid
            self._set_model(model)
            self.fresh = fresh
            self.cancelled = False
            res = self.rpc.call("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": prompt}]})
            time.sleep(0.1)
            if res.get("stopReason") == "cancelled" or self.sink.stopped:
                return "Stopped.", sid
            sink.say(self.seg)
            reply = self.seg.strip()
            if res.get("stopReason") == "refusal" and not reply:
                reply = "The model declined to answer."
            self.seg = ""
            if self.final_parts and reply:
                reply = reply                              # earlier segments were remarks; the last one is the reply
            return reply, sid
        except Exception as e:
            if self.sink.stopped:
                return "Stopped.", self.sid
            raise fail(self.lab, e, self.cred, " ".join(self.rpc.err_tail[-4:]) if self.rpc else "")
        finally:
            if self.rpc:
                self.rpc.close()

    def _authenticate(self, methods):
        ids = [m.get("id") for m in methods if isinstance(m, dict) and m.get("id")]
        keyish = [i for i in ids if re.search(r"key", i, re.I)]
        other = [i for i in ids if i not in keyish]
        want = (keyish or ids) if self.cred == "key" else (other or ids)
        try:
            self.rpc.call("authenticate", {"methodId": want[0]}, timeout=60)
        except RpcError as e:
            raise ProviderError(classify(e.message, self.cred, e.code) if classify(e.message, self.cred, e.code) != "other"
                                else ("badKey" if self.cred == "key" else "signedOut"), self.lab, e.message)

    def _set_model(self, model):
        if not model or model in ("default", self.lab):
            return
        for method, params in (("session/set_model", {"sessionId": self.sid, "modelId": model}),
                               ("session/set_config_option", {"sessionId": self.sid, "configId": "model", "value": model})):
            try:
                self.rpc.call(method, params, timeout=15)
                return
            except (RpcError, ProviderError):
                continue

    def cancel(self):
        self.cancelled = True
        if self.rpc and self.sid:
            self.rpc.notify("session/cancel", {"sessionId": self.sid})

    def ask_once(self, prompt, model, system=""):
        sink = NullSink()
        reply, _ = self.run_turn((system + "\n\n" if system else "") + prompt, model, None, sink, mcp=[])
        return reply or sink.text()


# ----------------------------------------------------------------- Codex app-server
class CodexProvider:
    """`codex app-server`: initialize, thread/start | thread/resume, turn/start, item/* notifications,
    item/*/requestApproval server requests, turn/completed (T3 Code: effect-codex-app-server)."""
    def __init__(self, lab, spec, cred="account"):
        self.lab, self.spec, self.cred, self.rpc = lab, spec, cred, None
        self.tid = self.turn = None
        self.sink, self.ab, self.cancelled = None, abilities(), False
        self.msgs, self.done, self.err, self.items = {}, threading.Event(), None, {}
        self.order = []

    def _notify(self, method, p):
        sink = self.sink
        if method == "item/agentMessage/delta":
            iid = p.get("itemId", "")
            if iid not in self.msgs:
                self.order.append(iid)
            self.msgs[iid] = self.msgs.get(iid, "") + str(p.get("delta", ""))
            sink.say(self.msgs[iid])
        elif method in ("item/reasoning/summaryTextDelta", "item/reasoning/textDelta"):
            self.think = getattr(self, "think", "") + str(p.get("delta", ""))
            sink.think(self.think)
        elif method == "item/started":
            it = p.get("item") or {}
            t = it.get("type")
            if t in ("commandExecution", "fileChange", "mcpToolCall", "webSearch", "dynamicToolCall"):
                sink.say_end()
                call = codex_call(it)
                if call:
                    self.items[it.get("id")] = call
                    sink.tool_call(it.get("id", ""), call[0], call[1], str(it.get("tool") or ""))
        elif method == "item/completed":
            it = p.get("item") or {}
            if it.get("id") in self.items:
                if it.get("type") == "fileChange":                    # the finished item carries the diff
                    call = codex_call(it)
                    if call:
                        self.items[it["id"]] = call
                        sink.tool_update(it["id"], call[0], call[1], "")
                out = str(it.get("aggregatedOutput") or it.get("output") or it.get("result") or "")[:800]
                sink.tool_done(it["id"], out, str(it.get("status")) in ("failed", "declined"))
            elif it.get("type") == "agentMessage" and it.get("text"):
                self.msgs[it.get("id", "")] = it["text"]
        elif method == "error":
            e = p.get("error") or {}
            if not p.get("willRetry"):
                self.err = (e.get("message") or "", e.get("codexErrorInfo"))
        elif method == "turn/completed":
            t = p.get("turn") or {}
            if t.get("status") == "failed" and t.get("error"):
                e = t["error"]
                self.err = (e.get("message") or "", e.get("codexErrorInfo"))
            self.done.set()

    def _request(self, method, p):
        if method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval", "item/permissions/requestApproval"):
            iid = str(p.get("itemId", ""))
            call = self.items.get(p.get("itemId"))
            if not call:
                cmd = method.startswith("item/command")
                call = ("Bash", {"command": _s(p.get("command")) or "a command", "description": ""}) if cmd else \
                       codex_call({"type": "fileChange", "changes": p.get("changes") or {"": {}}}) or ("Edit", {"file_path": ""})
            name, inp = call
            verdict = policy(self.ab, name, inp)
            if verdict == "ask":
                verdict = "allow" if self.sink.approve(name, inp, iid, str(p.get("reason") or "")) == "allow" else "deny"
            return {"decision": "accept" if verdict == "allow" and not self.sink.stopped else "decline"}
        raise RpcError(-32601, "not supported: " + method)

    def run_turn(self, prompt, model, sess, sink, mcp=None, cwd=None):
        self.sink = sink
        env = build_env(self.lab, self.cred, self.spec)
        try:
            self.rpc = Rpc(self.spec["argv"], env, str(cwd or HOME), self.lab, self._request, self._notify, header=False)
            self.rpc.call("initialize", {"clientInfo": {"name": "panacea-island", "title": "Panacea island chat", "version": "1"}}, timeout=45)
            self.rpc.notify("initialized")
            ab = self.ab
            base = {"cwd": str(cwd or HOME), "approvalPolicy": {"everything": "untrusted", "never": "never"}.get(_am().approvals_mode(), "on-request"),
                    "sandbox": "workspace-write" if ab["pc"] else "read-only"}
            if model and model not in ("default", self.lab):
                base["model"] = model
            servers = {s["name"]: {k: v for k, v in s.items() if k != "name"} for s in (mcp or [])}
            cfg = {"config": {"mcp_servers": servers}} if servers else {}
            tid = None
            if sess:
                try:
                    tid = ((self.rpc.call("thread/resume", {"threadId": sess, **base, **cfg}, timeout=60)).get("thread") or {}).get("id") or sess
                except RpcError:
                    tid = None
            if not tid:
                tid = ((self.rpc.call("thread/start", {**base, **cfg}, timeout=60)).get("thread") or {}).get("id")
            self.tid = tid
            r = self.rpc.call("turn/start", {"threadId": tid, "input": [{"type": "text", "text": prompt}],
                                             **({"model": model} if model and model not in ("default", self.lab) else {})}, timeout=60)
            self.turn = (r.get("turn") or {}).get("id")
            while not self.done.wait(0.5):
                if self.rpc.dead:
                    break
            if self.sink.stopped:
                return "Stopped.", tid
            if self.err:
                info = self.err[1]
                key = info if isinstance(info, str) else (next(iter(info)) if isinstance(info, dict) and info else "")
                kind = {"unauthorized": "signedOut", "usageLimitExceeded": "credits", "httpConnectionFailed": "offline",
                        "responseStreamConnectionFailed": "offline", "contextWindowExceeded": "contextTooLong",
                        "serverOverloaded": "rateLimited", "internalServerError": "crashed",
                        "responseTooManyFailedAttempts": "offline"}.get(key) or classify(self.err[0], self.cred)
                raise ProviderError(kind, self.lab, self.err[0])
            if self.rpc.dead and not self.done.is_set():
                raise ProviderError(classify(" ".join(self.rpc.err_tail), self.cred), self.lab, " ".join(self.rpc.err_tail[-3:]))
            sink.say_end()
            reply = (self.msgs.get(self.order[-1], "") if self.order else "").strip()
            return reply, tid
        except Exception as e:
            if self.sink.stopped:
                return "Stopped.", self.tid
            raise fail(self.lab, e, self.cred, " ".join(self.rpc.err_tail[-4:]) if self.rpc else "")
        finally:
            if self.rpc:
                self.rpc.close()

    def cancel(self):
        self.cancelled = True
        if self.rpc and self.tid and self.turn:
            try:
                threading.Thread(target=self.rpc.call, args=("turn/interrupt", {"threadId": self.tid, "turnId": self.turn}, 10), daemon=True).start()
            except Exception:
                pass

    def ask_once(self, prompt, model, system=""):
        sink = NullSink()
        reply, _ = self.run_turn((system + "\n\n" if system else "") + prompt, model, None, sink, mcp=[])
        return reply or sink.text()


# ----------------------------------------------------------------- OpenRouter (OpenAI-compatible HTTP API, key only)
class _HttpProc:
    """Stands in for a child process so the stop button (bridge.interrupt) can treat an HTTP turn like any other run."""
    def __init__(self, owner):
        self.owner = owner
    def poll(self):
        return None if self.owner.running else 0
    def send_signal(self, sig):
        pass
    def kill(self):
        self.owner.cancel()


class McpClient:
    """A minimal MCP client over stdio (initialize, tools/list, tools/call): how a model without its own agent loop
    gets the island's MCP tools (notebook, browser). Servers are given as in ACP session/new: {name, command, args, env[]}."""
    def __init__(self, spec, lab):
        self.name, self.tools = spec["name"], []
        env = {**os.environ, **{e["name"]: e["value"] for e in spec.get("env") or [] if isinstance(e, dict)}}
        self.rpc = Rpc([spec["command"], *spec.get("args", [])], env, str(HOME), lab, self._refuse, lambda m, p: None)
        self.rpc.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "panacea-island", "version": "1"}}, timeout=45)
        self.rpc.notify("notifications/initialized")
        self.tools = (self.rpc.call("tools/list", {}, timeout=45).get("tools") or [])

    @staticmethod
    def _refuse(method, params):
        raise RpcError(-32601, "not supported: " + method)

    def call(self, tool, args, timeout=300):
        r = self.rpc.call("tools/call", {"name": tool, "arguments": args or {}}, timeout=timeout)
        out = "".join(c.get("text", "") for c in r.get("content") or [] if isinstance(c, dict) and c.get("type") == "text")
        return out or json.dumps(r.get("structuredContent") or "", ensure_ascii=False), bool(r.get("isError"))

    def close(self):
        self.rpc.close()


def _http_kind(status, text):
    """HTTP status + the API's message -> a ProviderError kind."""
    k = {401: "badKey", 402: "credits", 404: "modelUnavailable", 408: "timeout", 429: "rateLimited"}.get(status)
    c = classify(f"HTTP {status} {text}", "key")
    return c if c in ("contextTooLong", "modelUnavailable", "credits", "rateLimited") else (k or c)


class OpenRouterProvider:
    """Chat through OpenRouter's /chat/completions (streaming SSE). The conversation is kept in a local file (there is no
    CLI session); the island's MCP tools are offered as function tools and run through the same approval policy as every lab.
    Text and tool calls; no images/attachments beyond what the prompt says."""
    MAX_ROUNDS, HIST_CHARS = 14, 160000

    def __init__(self, lab, spec, cred="key"):
        self.lab, self.spec, self.cred = lab, spec, "key"
        self.sink, self.ab, self.cancelled, self.running, self.resp = None, abilities(), False, False, None
        self.rpc = type("R", (), {})()
        self.rpc.proc = _HttpProc(self)
        self.dir = HOME / ".local/state/panacea-claude/openrouter"

    # --- the history file
    def _load(self, sess):
        try:
            d = json.loads((self.dir / (re.sub(r"[^A-Za-z0-9_-]", "", str(sess)) + ".json")).read_text())
            return d if isinstance(d.get("messages"), list) else {"system": "", "messages": []}
        except (OSError, ValueError, AttributeError):
            return {"system": "", "messages": []}

    def _save(self, sid, d):
        msgs = d["messages"]
        while len(json.dumps(msgs)) > self.HIST_CHARS and len(msgs) > 2:    # forget the oldest exchange, at a user message
            i = next((n for n in range(1, len(msgs)) if msgs[n].get("role") == "user"), None)
            if i is None:
                break
            del msgs[:i]
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.dir / (sid + ".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False))
            os.replace(tmp, self.dir / (sid + ".json"))
        except OSError:
            pass

    # --- one streamed completion -> (text, tool_calls, finish_reason)
    def _complete(self, model, messages, tools, on_text, on_think):
        import urllib.request, urllib.error
        key = key_of(self.lab)
        if not key:
            raise ProviderError("badKey", self.lab, "key missing from the keyring")
        body = {"model": model or "openrouter/auto", "messages": messages, "stream": True}
        if tools:
            body["tools"] = tools
        req = urllib.request.Request(self.spec["url"].rstrip("/") + "/chat/completions", data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                                              "X-Title": "Panacea island chat", "User-Agent": "panacea-island"})
        try:
            self.resp = urllib.request.urlopen(req, timeout=120)
        except urllib.error.HTTPError as e:
            try:
                d = json.loads(e.read().decode("utf-8", "replace"))
                msg = (d.get("error") or {}).get("message") if isinstance(d.get("error"), dict) else str(d.get("error") or d)
            except (ValueError, OSError):
                msg = e.reason
            raise ProviderError(_http_kind(e.code, msg or ""), self.lab, f"HTTP {e.code} {msg}")
        except (urllib.error.URLError, OSError) as e:
            raise ProviderError(classify(str(e)) if classify(str(e)) in ("timeout", "offline") else "offline", self.lab, str(e))
        text, calls, finish = "", {}, ""
        try:
            for raw in self.resp:
                if self.cancelled or self.sink.stopped:
                    break
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue                                    # ": OPENROUTER PROCESSING" keep-alives
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    ch = json.loads(data)
                except ValueError:
                    continue
                if ch.get("error"):
                    e = ch["error"] if isinstance(ch["error"], dict) else {"message": str(ch["error"])}
                    raise ProviderError(_http_kind(int(e.get("code") or 0) if str(e.get("code") or "").isdigit() else 0, e.get("message", "")), self.lab, str(e.get("message", "")))
                for c in ch.get("choices") or []:
                    dl = c.get("delta") or {}
                    if dl.get("reasoning"):
                        on_think(dl["reasoning"])
                    if dl.get("content"):
                        text += dl["content"]
                        on_text(text)
                    for tc in dl.get("tool_calls") or []:
                        t = calls.setdefault(tc.get("index", 0), {"id": "", "name": "", "args": ""})
                        t["id"] = tc.get("id") or t["id"]
                        f = tc.get("function") or {}
                        t["name"] = f.get("name") or t["name"]
                        t["args"] += f.get("arguments") or ""
                    finish = c.get("finish_reason") or finish
        except (OSError, ValueError) as e:
            if not (self.cancelled or self.sink.stopped):
                raise ProviderError("offline", self.lab, str(e))
        finally:
            try:
                self.resp.close()
            except OSError:
                pass
        return text, [calls[i] for i in sorted(calls)], finish

    # --- tools
    def _start_tools(self, mcp):
        """-> (function tools for the API, {exposed name: (client, tool name, internal name)})"""
        tools, route = [], {}
        for spec in mcp or []:
            try:
                cl = McpClient(spec, self.lab)
            except Exception:
                continue                                        # one broken server must not stop the chat
            self.clients.append(cl)
            for t in cl.tools:
                exposed = re.sub(r"[^A-Za-z0-9_-]", "_", f"{cl.name}__{t.get('name')}")[:64]
                route[exposed] = (cl, t.get("name"), f"mcp__{cl.name}__{t.get('name')}")
                tools.append({"type": "function", "function": {"name": exposed, "description": str(t.get("description") or "")[:900],
                              "parameters": t.get("inputSchema") or {"type": "object", "properties": {}}}})
        return tools, route

    def _run_tool(self, call, route):
        name = call["name"]
        cl, tool, internal = route.get(name, (None, name, name))
        try:
            args = json.loads(call["args"] or "{}")
            if not isinstance(args, dict):
                args = {}
        except ValueError:
            args = {}
        tid = call["id"] or ("or-" + str(time.time()))
        self.sink.tool_call(tid, internal, args, tool)
        if cl is None:
            self.sink.tool_done(tid, "unknown tool", True)
            return "Error: unknown tool"
        verdict = policy(self.ab, internal, args, tool)
        if verdict == "ask":
            verdict = "allow" if self.sink.approve(internal, args, tid, "") == "allow" else "deny"
        if verdict != "allow" or self.sink.stopped:
            self.sink.tool_done(tid, "refused", True)
            return "The owner declined this action. Do not retry it; say so and stop."
        try:
            out, bad = cl.call(tool, args)
        except (RpcError, ProviderError) as e:
            out, bad = f"Error: {getattr(e, 'message', e)}", True
        self.sink.tool_done(tid, out[:800], bad)
        return out[:12000]

    # --- a turn
    def run_turn(self, prompt, model, sess, sink, mcp=None, cwd=None):
        self.sink, self.cancelled, self.running, self.clients = sink, False, True, []
        try:
            d = self._load(sess) if sess else {"system": "", "messages": []}
            sid = sess if sess and (self.dir / (re.sub(r"[^A-Za-z0-9_-]", "", str(sess)) + ".json")).exists() else "or-%d" % int(time.time() * 1000)
            m = re.match(r"<instructions>\n(.*?)\n</instructions>\n\n(.*)$", prompt, re.S)
            if m:                                               # the brief becomes the system message
                d["system"], prompt = m.group(1), m.group(2)
            msgs = d["messages"]
            msgs.append({"role": "user", "content": prompt})
            tools, route = self._start_tools(mcp)
            final = ""
            for _ in range(self.MAX_ROUNDS):
                api = ([{"role": "system", "content": d["system"]}] if d["system"] else []) + msgs
                text, calls, finish = self._complete(model if model not in ("default", self.lab) else "", api, tools,
                                                     sink.say, lambda t: sink.think(t))
                if self.cancelled or sink.stopped:
                    self._save(sid, d)
                    return "Stopped.", sid
                sink.say_end()
                if not calls:
                    msgs.append({"role": "assistant", "content": text})
                    final = text.strip()
                    if finish == "length" and not final:
                        raise ProviderError("contextTooLong", self.lab, "the answer hit the model's length limit")
                    break
                msgs.append({"role": "assistant", "content": text or None, "tool_calls": [
                    {"id": c["id"] or "call_%d" % i, "type": "function", "function": {"name": c["name"], "arguments": c["args"] or "{}"}}
                    for i, c in enumerate(calls)]})
                for i, c in enumerate(calls):
                    c["id"] = c["id"] or "call_%d" % i
                    msgs.append({"role": "tool", "tool_call_id": c["id"], "content": self._run_tool(c, route)})
            else:
                final = "I stopped after too many tool steps; say \"continue\" to carry on."
                msgs.append({"role": "assistant", "content": final})
            self._save(sid, d)
            return final, sid
        except Exception as e:
            if self.sink.stopped:
                return "Stopped.", sess
            raise fail(self.lab, e, "key")
        finally:
            self.running = False
            for cl in getattr(self, "clients", []):
                try:
                    cl.close()
                except Exception:
                    pass

    def cancel(self):
        self.cancelled = True
        try:
            if self.resp:
                self.resp.close()
        except OSError:
            pass

    def ask_once(self, prompt, model, system=""):
        self.sink, self.running, self.clients = NullSink(), True, []
        try:
            text, _, _ = self._complete(model if model not in ("default", self.lab) else "",
                                        ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}],
                                        None, lambda t: None, lambda t: None)
            return text.strip()
        except Exception as e:
            raise fail(self.lab, e, "key")
        finally:
            self.running = False


# ----------------------------------------------------------------- Claude, for sub-turns only
class ClaudeSub:
    """One-shot Claude for co-op skills: no tools, no session saved, nothing in the owner's history."""
    def __init__(self, lab="claude", spec=None, cred="account"):
        self.lab, self.cred = lab, cred
    def ask_once(self, prompt, model, system=""):
        cmd = [str(HOME / ".local/bin/claude"), "-p", "--output-format", "json", "--tools", "", "--no-session-persistence"]
        if system:
            cmd += ["--append-system-prompt", system]
        if model and model not in ("claude", "default"):
            cmd += ["--model", model]
        env = build_env("claude", self.cred)
        try:
            r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=300, env=env, cwd=str(HOME))
        except subprocess.TimeoutExpired as e:
            raise ProviderError("timeout", "claude", str(e))
        except FileNotFoundError as e:
            raise ProviderError("notInstalled", "claude", str(e))
        except OSError as e:
            raise ProviderError("crashed", "claude", str(e))
        try:
            d = json.loads(r.stdout)
        except ValueError:
            raise ProviderError(classify(r.stderr or r.stdout, self.cred), "claude", (r.stderr or r.stdout)[:300])
        if d.get("is_error"):
            raise ProviderError(classify(d.get("result"), self.cred), "claude", str(d.get("result"))[:300])
        return str(d.get("result") or "").strip()


def make(lab, cred="account"):
    spec = labs().get(lab)
    if not spec:
        raise ProviderError("other", lab, "unknown lab")
    cls = {"acp": AcpProvider, "codex": CodexProvider, "claude": ClaudeSub, "openrouter": OpenRouterProvider}.get(spec.get("kind"))
    if not cls:
        raise ProviderError("other", lab, "unknown provider kind")
    return cls(lab, spec, cred)
