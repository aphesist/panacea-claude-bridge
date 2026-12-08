#!/usr/bin/env python3
"""Local bridge: Panacea island chat -> Claude Code (your Claude subscription).

Panacea's chat (scripts/chat.py) speaks the OpenAI /chat/completions format.
This answers that format on 127.0.0.1 only and forwards each message to
`claude -p`, resuming the same Claude Code session while the conversation
continues, so Claude keeps context without resending the whole history.

Claude runs from your home folder, so it shares Claude Code's memory and
CLAUDE.md for it (the same "system" context as your terminal sessions).

Security:
  - listens on 127.0.0.1 only, and requires the bearer token in
    ~/.config/panacea-claude/token (so web pages can't use it via localhost)
  - without asking: web search, reading web pages, reading files (except
    secrets: ~/.ssh, ~/.gnupg, keyrings, this bridge's token...)
  - everything else (commands, opening apps, file edits) shows an Allow/Deny
    card in the island (approve-mcp.py); no answer within 30 s = denied.
    Root work goes through pkexec, i.e. Panacea's own password prompt.
"""
import base64, hashlib, importlib.util, json, mimetypes, os, pathlib, re, secrets, signal, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOME = pathlib.Path.home()
HERE = pathlib.Path(__file__).resolve().parent              # sysprofile.py and approve-mcp.py sit next to this file
sys.path.insert(0, str(HERE))                                # python3 -I does not add the script's folder
import providers as P                                         # other labs: Codex app-server, ACP agents, co-op sub-turns
import skills as SK                                           # the one skill registry, for every model
_am = importlib.util.spec_from_file_location("approve_mcp", HERE / "approve-mcp.py")
AM = importlib.util.module_from_spec(_am)
sys.modules["approve_mcp"] = AM
_am.loader.exec_module(AM)                                    # approval cards for labs that don't run our MCP server
HOST, PORT = "127.0.0.1", int(os.environ.get("PANACEA_BRIDGE_PORT") or 47321)   # the port override is for tests (with a fake HOME)
CLAUDE = str(HOME / ".local/bin/claude")
CONF = HOME / ".config/panacea-claude"
STATE = HOME / ".local/state/panacea-claude/state.json"
WORKDIR = HOME                                           # same project (memory, CLAUDE.md) as your sessions
APPROVE = pathlib.Path(__file__).resolve().with_name("approve-mcp.py")
ATTACH = HOME / ".cache/panacea-claude/attachments"
LIVE = HOME / ".cache/panacea-claude/live.json"         # progress for the chat (patched ChatView)
CACHE = LIVE.parent                                       # approve-mcp.py leaves its decisions here
TIMEOUT = 0                                              # no limit: a reply runs until done (Stop ends it); chat.py waits as long

SYSTEM = (
    "You are the sysadmin of this computer, answering in a small chat panel on its desktop "
    "(the Panacea shell's island, Hyprland on Arch). You know the machine (profile below) and look things up "
    "on it before guessing: check logs (journalctl), configs, package versions and running services, "
    "and use the web for current docs and known issues. Diagnose first, then fix with the smallest change, "
    "and say how to undo anything non-trivial. "
    "The panel renders Markdown: paragraphs, headings (#..###), '-' and '1.' lists (nested by two spaces, '- [ ]' task "
    "boxes), **bold**, *italic*, ~~strikethrough~~ (all of them also around `code`), > quotes, --- rules, tables, "
    "`inline code` (shown in a colour; one click copies it) and ``` fenced blocks (shown in a box; one click copies the "
    "whole block), and ![caption](path) on its own line, which shows a picture (or a video's first frame with a play mark) "
    "right in the chat; a click opens it (pictures in the island viewer, videos in mpv). Put anything the owner may type, paste or look for - commands, paths, "
    "package and service names, settings, keys - in inline code, and runnable steps in a fenced block, one command per "
    "line, nothing else in it (no prompts like $, no comments the shell can't take). Use a list for steps or several items. "
    "Links open on click: when the owner would want to see something rather than type it - a picture, screenshot, "
    "document, folder, log file, web page - give it as a Markdown link with a short name, e.g. [the screenshot](~/Pictures/x.png) "
    "or [the wiki page](https://wiki.archlinux.org/...); absolute or ~ paths open in their app, folders in the file manager. "
    "When they'd want to paste or type it (a path for a config, a command, a value), use inline code, which copies. "
    "Keep answers concise unless asked for detail. Attached files are given as paths you may Read. "
    "You can search the web, read files, run commands, open apps (`hyprctl dispatch exec <app>`, `xdg-open <file-or-url>`) "
    "and edit files. What asks first is the owner's choice (Settings > AI): by default anything that changes things "
    "(edits, commands that change the system, deletions, posting to the network) shows them an Allow/Deny card, and "
    "the destructive ones (deleting trees, root, disks, force pushes, removing packages, power) always do unless they "
    "turned every question off; reading, searching and fetching never ask. A safety check may block risky "
    "actions they didn't ask for. Before each action, say in one short sentence what you are about to do and why, "
    "so a card can explain it. If one is denied or blocked, say so and stop; don't look for a way around it. "
    "For anything that needs root, use `pkexec <command>` (never sudo): it asks for the password in the island. "
    "Your memory and notes are shared with the owner's other Claude Code sessions on this machine."
)
# ----------------------------------------------------------------- memory across clears
# One Claude for the island: the chat's "new chat" only clears the view, the same Claude
# Code session carries on (it compacts itself when long). Beyond the session, two files:
#   notebook.md  - Claude's own working notes (what's in progress, decisions, things to carry
#                  forward). Claude keeps it; its contents ride along with every message.
#   journal/     - every exchange, logged by the bridge (YYYY-MM.md). Claude searches it when
#                  something from before isn't in context; a fresh session starts with its tail.
NOTES = HOME / ".local/share/panacea-claude/notebook"
NOTEBOOK = NOTES / "notebook.md"
JOURNAL = NOTES / "journal"
NOTEBOOK_MAX = 10000          # chars of the notebook sent along
SESSION_MAX = 80 * 1024 * 1024   # a session file past this starts afresh (the notebook carries on)
NOTEBOOK_SEED = (
    "# Island notebook\n\n"
    "Claude's working notes for the Panacea island chat. Kept across cleared chats and new sessions.\n\n"
    "## In progress\n\n## Decisions and preferences\n\n## To remember\n")
NOTEBOOK_PROMPT = (
    "Your notebook is {nb}: your own working notes, kept across cleared chats and new sessions, and sent "
    "with every message (below). Keep it current yourself with Edit: what is in progress and where it stands, "
    "decisions made, what the owner asked you to keep in mind, follow-ups. Update it when something worth "
    "carrying forward happens (not for every message), keep it short and tidy (under ~150 lines), and rewrite "
    "or remove stale entries instead of piling up. Lasting facts about the owner or the machine still go to "
    "your memory files as usual. Every exchange is also logged automatically in {jr}/YYYY-MM.md; when the owner "
    "refers to something earlier that isn't in your context, search it (Grep) before saying you don't know. "
    "The owner doesn't need to manage any of this.")


def notebook():
    try:
        t = NOTEBOOK.read_text()
    except OSError:
        NOTES.mkdir(parents=True, exist_ok=True)
        NOTEBOOK.write_text(NOTEBOOK_SEED)
        t = NOTEBOOK_SEED
    if len(t) > NOTEBOOK_MAX:
        t = t[:NOTEBOOK_MAX] + "\n[... notebook cut here: it is too long, tidy it up]"
    return (NOTEBOOK_PROMPT.format(nb=NOTEBOOK, jr=JOURNAL)
            + "\n\n<notebook>\n" + t.strip() + "\n</notebook>")


def journal_add(prompt, answer, tools, who="Claude"):
    """Append one exchange to this month's journal."""
    try:
        JOURNAL.mkdir(parents=True, exist_ok=True)
        clip = lambda x, n: x if len(x) <= n else x[:n] + " [...]"
        entry = f"\n## {time.strftime('%Y-%m-%d %H:%M')}\n\nOwner: {clip(prompt.strip(), 2000)}\n\n"
        if tools:
            entry += "Tools: " + "; ".join(clip(t, 120) for t in tools[:15]) + ("; ..." if len(tools) > 15 else "") + "\n\n"
        entry += f"{who}: {clip(answer.strip(), 4000)}\n"
        with open(JOURNAL / time.strftime("%Y-%m.md"), "a") as f:
            f.write(entry)
    except OSError:
        pass


def journal_tail(n=8000):
    """The end of the journal (this month, else last month), for a fresh session."""
    try:
        files = sorted(JOURNAL.glob("*.md"))
    except OSError:
        return ""
    t = ""
    for f in reversed(files[-2:]):
        t = f.read_text() + t
        if len(t) >= n:
            break
    if len(t) > n:
        t = t[-n:]
        t = t[t.find("\n## ") + 1:] if "\n## " in t else t
    return t.strip()


def session_ok(sid):
    if not sid:
        return False
    f = HOME / ".claude/projects" / str(WORKDIR).replace("/", "-") / f"{sid}.jsonl"
    try:
        return f.stat().st_size < SESSION_MAX
    except OSError:
        return False


PROFILE = CACHE / "system-profile.md"       # sysprofile.py: hardware, OS, services + the owner's notes
PROFILE_MAX_AGE = 6 * 3600


def profile():
    """The machine profile, rebuilt when missing, older than a few hours or after a package change."""
    try:
        age = time.time() - PROFILE.stat().st_mtime
        stale = age > PROFILE_MAX_AGE or os.path.getmtime("/var/log/pacman.log") > PROFILE.stat().st_mtime \
            or os.path.getmtime(HOME / ".config/panacea-claude/notes.md") > PROFILE.stat().st_mtime
    except OSError:
        stale = True
    if stale:
        subprocess.run(["python3", "-I", str(HERE / "sysprofile.py"), "--write"],
                       capture_output=True, timeout=30)
    try:
        return PROFILE.read_text()
    except OSError:
        return ""
ALLOWED = ["WebSearch", "WebFetch", "Read", "Glob", "Grep",
           "Edit(~/.local/share/panacea-claude/notebook/notebook.md)",   # its own notebook: no card
           "Write(~/.local/share/panacea-claude/notebook/notebook.md)"]
DENIED = [f"Read({p})" for p in ("~/.ssh/**", "~/.gnupg/**", "~/.local/share/keyrings/**",
                                 "~/.config/panacea-claude/**", "~/.config/proton*/**",
                                 "~/.local/share/proton*/**", "~/.local/share/panacea/vault*")]
# Auto mode, like the CLI's: a classifier lets through what you asked for and blocks
# risky things you didn't (Claude is told why and carries on). These always ask
# anyway, with the island's Allow/Deny card: deleting trees, root, disks, history
# rewrites, removing packages, ending the session or powering off.
ASK = [f"Bash({c})" for c in AM.DESTRUCTIVE_CMDS]          # one list, in approve-mcp.py, for every model
SETTINGS = json.dumps({"permissions": {"ask": ASK}})
MCP_PANACEA = {"panacea": {"command": "python3", "args": ["-I", str(APPROVE)]}}

# ----------------------------------------------------------------- the browser (Claudezilla)
# Claude can use the owner's own Zen through the Claudezilla extension + its MCP server
# (~/.local/share/claudezilla). Settings > Claude in the island: on/off, and what asks first.
PANACEA_CFG = HOME / ".config/panacea/settings.json"
CLAUDEZILLA = HOME / ".local/share/claudezilla/mcp/server.js"
FX = "mcp__claudezilla__firefox_"
FX_READ = [FX + t for t in (
    "get_content", "get_accessibility_snapshot", "get_page_state", "diff_page_state", "find",
    "get_element", "get_tabs", "screenshot", "get_console", "get_network",
    "diagnose", "wait_for", "scroll", "loop_status", "get_slot_requests", "activate")]
FX_YOURS = [FX + "list_all_tabs", FX + "attach_tab"]   # your own tabs: always a card, whatever the mode (ask beats allow)
FX_ACT = [FX + t for t in (
    "navigate", "create_window", "click", "type", "press_key", "close_tab", "close_window",
    "attach_tab", "detach_tab", "resize_window", "set_viewport", "set_config", "set_private_mode",
    "handle_consent", "start_loop", "stop_loop", "request_tab_space", "grant_tab_space")]
FX_NEVER = [FX + "evaluate"]          # runs JavaScript in your pages: off, like Claudezilla's default
BROWSER_PROMPT = (
    "You can use a web browser through the claudezilla tools (firefox_*): Zen with a separate profile that "
    "exists only for you (claude-zen-sandbox). The owner's own Zen and its tabs are out of your reach by design; "
    "don't try to reach them. This profile is only signed in where the owner logged in to it by hand. "
    "It starts by itself on your first browser call (allow up to a minute). Its window opens where the owner chose "
    "in Settings > Claude (by default its own desktop, workspace 10 / Super+0) so they can watch you work; it never "
    "takes focus. For sites that need a login (WhatsApp Web, etc.) ask them to log in in that window by hand "
    "(e.g. scan the QR code); never ask for passwords. Read pages with "
    "firefox_get_accessibility_snapshot (cheaper than screenshots). Close the tabs you opened when you're done "
    "unless they want them kept. Never buy, send, post, delete or change account settings unless they asked "
    "for exactly that."
)
BROWSER_PROMPT_SPACE = (
    "You can use the owner's own Zen browser through the claudezilla tools (firefox_*), signed in as them. "
    "Every tab you open goes, in the background, into their \"Claude\" Space; you can only act on tabs you opened. "
    "Their other tabs are theirs: only touch one when they explicitly ask, via firefox_list_all_tabs and "
    "firefox_attach_tab (both show them a card), and firefox_detach_tab when done. Never switch their view or Space. "
    "Read pages with firefox_get_accessibility_snapshot (cheaper than screenshots). Leave your tabs open unless they "
    "ask you to close them. Never buy, send, post, delete or change account settings unless they asked for exactly that. "
    "If a tool says the extension isn't connected, ask them to open Zen."
)
BROWSER_BLOCKED = (
    "The browser tools are switched off for this run: the owner's own Zen profile still has the Claudezilla "
    "add-on, and Claude may only use its separate profile. If they ask for the browser, tell them to remove "
    "Claudezilla from their Zen (about:addons > Claudezilla > Remove)."
)
ZEN = HOME / ".config/zen"
ZEN_CLAUDE = ZEN / "claude"


def own_zen_has_claudezilla():
    """True if any of the owner's own Zen profiles (not Claude's) has the add-on installed."""
    for ej in ZEN.glob("*/extensions.json"):
        if ej.parent == ZEN_CLAUDE:
            continue
        try:
            # removed in about:addons = pendingUninstall (and inactive) until Zen restarts: that one is gone
            if any(a.get("id") in ("claudezilla@boot.industries", "claude-zen@aphesist") and not a.get("pendingUninstall")
                   for a in json.loads(ej.read_text()).get("addons", [])):
                return True
        except (OSError, ValueError):
            continue
    return False


def panacea_cfg():
    try:
        return json.loads(PANACEA_CFG.read_text())
    except (OSError, ValueError):
        return {}


def run_config():
    """-> (mcp json, allowed, ask, denied, extra prompt) for this run, from the island's settings."""
    cfg = panacea_cfg()
    servers, allowed, ask, denied, extra = dict(MCP_PANACEA), list(ALLOWED), list(ASK), list(DENIED), ""
    space = cfg.get("claudeBrowserMode", "space") != "profile"   # space: a Space in your own Zen
    if cfg.get("claudeBrowser", True) and CLAUDEZILLA.exists() and not space and own_zen_has_claudezilla():
        extra = BROWSER_BLOCKED          # sandbox broken: no browser at all until it's fixed
    elif cfg.get("claudeBrowser", True) and CLAUDEZILLA.exists():
        # one agent for every message (its tabs stay open and usable between replies);
        # needs claude-zen-sandbox's patched MCP server (CLAUDEZILLA_AGENT_ID / _KEEP_TABS)
        env = {"CLAUDEZILLA_AGENT_ID": "agent_panacea_island", "CLAUDEZILLA_KEEP_TABS": "1",
               "CLAUDEZILLA_AGENT_TIMEOUT_MS": "0"}
        servers["claudezilla"] = {"command": "/usr/bin/node", "args": [str(CLAUDEZILLA), "--tools", "all"], "env": env}
        if space:
            env["CLAUDEZILLA_ZEN_SPACE"] = "1"
        elif cfg.get("claudeBrowserAutostart", True):      # Claude's Zen starts on its first browser call
            env |= {
                "CLAUDEZILLA_AUTOSTART_CMD": json.dumps(["systemctl", "--user", "start", "zen-claude.service"]),
                "CLAUDEZILLA_AUTOSTART_WAIT_MS": "60000"}
        mode = cfg.get("claudeBrowserAsk", "actions")      # actions | all | none
        if mode == "all":
            ask += FX_READ + FX_ACT
        elif mode == "none":
            allowed += FX_READ + FX_ACT
        else:
            allowed += FX_READ
            ask += FX_ACT
        denied += FX_NEVER
        ask += FX_YOURS
        extra = BROWSER_PROMPT_SPACE if space else BROWSER_PROMPT
    mode = AM.approvals_mode()                  # Settings > AI > Ask before (approve-mcp.py holds the one policy)
    fx = FX_READ + FX_ACT + FX_YOURS if "claudezilla" in servers else []
    if mode == "never":
        ask = []
        allowed += fx
    elif mode == "everything":
        ask += ["Read", "Glob", "Grep", "WebSearch", "WebFetch", "Bash"] + fx
    return json.dumps({"mcpServers": servers}), allowed, ask, denied, extra

for d in (CONF, STATE.parent, WORKDIR, ATTACH):
    d.mkdir(parents=True, exist_ok=True)
TOKEN_FILE = CONF / "token"
if not TOKEN_FILE.exists():
    TOKEN_FILE.write_text(secrets.token_urlsafe(32))
    TOKEN_FILE.chmod(0o600)
TOKEN = TOKEN_FILE.read_text().strip()
LOCK = threading.Lock()
CARDS = []   # this run's answered approvals with their outcome (done / failed / denied)
STEPS = []   # this run's timeline (text, tool and card steps, in order)
META = {"lab": "claude", "labName": "Claude", "model": ""}   # who answers this run: every live/approval/notification event carries it
RUN = {"proc": None, "stopped": False, "open": False, "pending": 0}   # the run in progress, so the chat can stop it
COMMANDS = CACHE / "commands.json"      # Claude Code's slash commands, for the chat's / picker


def refresh_commands():
    """Ask Claude Code (SDK control protocol, no model call) for its slash commands."""
    try:
        p = subprocess.Popen([CLAUDE, "-p", "--input-format", "stream-json", "--output-format", "stream-json",
                              "--verbose"], cwd=WORKDIR, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True)
        timer = threading.Timer(30, p.kill)
        timer.start()
        p.stdin.write(json.dumps({"type": "control_request", "request_id": "cmds",
                                  "request": {"subtype": "initialize"}}) + "\n")
        p.stdin.flush()
        for line in p.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "control_response":
                cmds = ((ev.get("response") or {}).get("response") or {}).get("commands") or []
                out = [{"name": c.get("name", ""), "description": c.get("description", ""),
                        "argumentHint": c.get("argumentHint", "")} for c in cmds if c.get("name")
                       and not c["name"].startswith("__")]
                have = {c["name"] for c in out}
                out += [c for c in SK.picker_entries() if c["name"] not in have]   # the registry's skills, for every model
                tmp = COMMANDS.with_suffix(".tmp")
                tmp.write_text(json.dumps(out, ensure_ascii=False))
                os.replace(tmp, COMMANDS)
                break
        timer.cancel()
        p.kill()
    except Exception:
        pass


def commands_loop():
    while True:
        refresh_commands()
        time.sleep(6 * 3600)


RUN_IO = threading.Lock()   # guards writing to the run's stdin (a message can arrive mid-run)


def _user_line(text):
    return json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n"


def attach_line(path):
    """How an attached file reaches Claude, the same for every message: a line with its path."""
    mime = mimetypes.guess_type(str(path))[0] or ""
    return f"[Attached {'image' if mime.startswith('image/') else 'file'}: {path}]"


def with_files(text, files):
    return "\n\n".join(x for x in [text.strip(), "\n".join(attach_line(f) for f in files)] if x)


def inject(text):
    """A message sent while Claude works goes straight into the running turn (like typing in the
    CLI while it works): Claude Code hands it over at its next tool step. False when no run is
    open to take it (the chat then queues it for the next turn)."""
    with RUN_IO:
        proc = RUN["proc"]
        if not text.strip() or not proc or proc.poll() is not None or not RUN["open"] or RUN["stopped"]:
            return False
        try:
            proc.stdin.write(_user_line(text))
            proc.stdin.flush()
        except (OSError, ValueError):
            return False
        RUN["pending"] += 1
        return True


def _idle_close(proc, wait=30):
    """Close the input after `wait` s unless a new turn started (a message, or a task's notification)."""
    mark = RUN.get("turns", 0)
    def check():
        with RUN_IO:
            quiet = RUN.get("turns", 0) == mark and RUN["pending"] <= 0
        if quiet:
            _close_input(proc)
    threading.Timer(wait, check).start()


def _close_input(proc):
    """No more messages for this run: closing stdin lets claude exit after its last turn."""
    with RUN_IO:
        RUN["open"] = False
        try:
            proc.stdin.close()
        except (OSError, ValueError):
            pass


def interrupt():
    """Stop the current run (like Esc in the CLI). The session is kept: the next message resumes it."""
    proc = RUN["proc"]
    if not proc or proc.poll() is not None:
        return False
    RUN["stopped"] = True
    if RUN.get("cancel"):                  # a non-Claude lab: ask its agent to stop (ACP session/cancel, Codex turn/interrupt)
        try:
            RUN["cancel"]()
        except Exception:
            pass
    proc.send_signal(signal.SIGINT)
    threading.Timer(4, lambda: proc.poll() is None and proc.kill()).start()
    try:                                   # a card that was waiting goes away with the run
        (CACHE / "approval.json").write_text("{}")
    except OSError:
        pass
    return True


def close_stale_run():
    """live.json still says busy but no run exists (the bridge or the machine restarted
    mid-answer): close it, or the chat spins forever and its stop button has nothing to stop."""
    if not LOCK.acquire(blocking=False):   # a request is being served: not stale
        return False
    try:
        live = json.loads(LIVE.read_text())
        if not live.get("busy"):
            return False
        timeline = [st for st in live.get("steps") or [] if st.get("k") in ("text", "tool", "card", "you")]
        write_live({"busy": False, "steps": [], "last": {
            "at": live.get("at"), "cards": [], "timeline": timeline[-200:], "run": {},
            "answer": 'Interrupted: the island restarted while Claude was working. Say "continue" to pick it up.'}})
        (CACHE / "approval.json").write_text("{}")   # a card that was waiting has no run either
        return True
    except (OSError, ValueError):
        return False
    finally:
        LOCK.release()


def load_state():
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {}


def save_state(s):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(s))
    os.replace(tmp, STATE)


def text_of(content):
    """Flatten OpenAI content (string or parts). Images are saved for Read."""
    if isinstance(content, str):
        return content
    out = []
    for part in content or []:
        if part.get("type") == "text":
            out.append(part.get("text", ""))
        elif part.get("type") == "image_url":
            url = (part.get("image_url") or {}).get("url", "")
            if url.startswith("data:") and ";base64," in url:
                mime, b64 = url[5:].split(";base64,", 1)
                data = base64.b64decode(b64)
                ext = mimetypes.guess_extension(mime) or ".bin"
                path = ATTACH / (hashlib.sha256(data).hexdigest()[:16] + ext)
                path.write_bytes(data)
                out.append(f"[Attached image: {path}]")
    return "\n\n".join(x for x in out if x)


WRITE_LIVE = threading.Lock()   # co-op panels write from several threads at once


def write_live(obj):
    with WRITE_LIVE:
        for _ in range(3):
            try:
                data = json.dumps(obj, ensure_ascii=False)
                break
            except RuntimeError:        # a panel thread changed a step mid-dump: again
                time.sleep(0.01)
        else:
            return
        tmp = LIVE.with_suffix(".tmp")
        tmp.write_text(data)
        os.replace(tmp, LIVE)


def step_of(block):
    """A content block from the stream -> a short progress line, or None."""
    t = block.get("type")
    if t == "thinking" and block.get("thinking", "").strip():
        return {"k": "think", "t": block["thinking"].strip()[-600:]}
    if t == "text" and block.get("text", "").strip():
        return {"k": "text", "t": block["text"].strip()[:4000]}
    if t == "tool_use":
        name, inp = block.get("name", ""), block.get("input") or {}
        if name in ("ToolSearch", "TodoWrite"):      # internal bookkeeping (TodoWrite becomes the plan: live["todos"])
            return None
        if name in ("Agent", "Task"):                # a subagent: one grouped row in the chat, its steps under it
            return {"k": "tool", "n": name, "agent": True, "t": str(inp.get("description") or inp.get("subagent_type") or "Subagent")[:200],
                    "id": block.get("id", ""), "d": str(inp.get("prompt") or "")[:1000], "done": False}
        label = label_of(name, inp, extra=False)
        # "d": what it ran, shown when the line is opened in the chat; "done" once its result is in
        return {"k": "tool", "n": name, "t": label[:300], "id": block.get("id", ""), "d": detail_of(name, inp), "done": False}
    return None


def label_of(name, inp, extra=True):
    """A tool call in words, the way the chat reads Claude's steps ("Reading <file>", "Running <cmd>"...)."""
    s = lambda k: str(inp.get(k) or "")
    if name == "Bash":
        return s("description") or ("Running " + s("command"))
    if name == "Read":
        return "Reading " + s("file_path")
    if name == "Glob":
        return "Looking for " + s("pattern")
    if name == "Grep":
        return "Searching files for " + s("pattern")
    if name == "Edit":
        return "Editing " + s("file_path")
    if name == "Write":
        return "Writing " + s("file_path")
    if name == "WebSearch":
        return "Searching the web: " + s("query")
    if name == "WebFetch":
        return "Reading " + s("url")
    if name.startswith(FX):
        return FX_LABELS.get(name.removeprefix(FX), lambda i: "")(inp) or "Using " + name
    if not extra:                                # Claude's own unknown tools: as ever
        return "Using " + name
    # an agent's unknown tool: its own name and the most relevant thing it was given
    arg = next((s(k) for k in ("command", "file_path", "path", "url", "query", "pattern", "name", "text", "prompt", "description") if inp.get(k)), "")
    if not arg:
        arg = next((str(v) for v in inp.values() if isinstance(v, (str, int, float)) and str(v).strip()), "")
    nice = name.removeprefix("mcp__").replace("__", " ").replace("_", " ") if not name.startswith("mcp__") else name
    return ("Using " + nice + (" " + " ".join(arg.split())[:120] if arg else "")).strip()


def detail_of(name, inp):
    """A tool call's input, as you'd want to read it when you open its line in the chat."""
    s = lambda k: str(inp.get(k) or "")
    if name == "Bash":
        d = s("command")
    elif name == "Edit":
        d = s("file_path") + "\n- " + s("old_string")[:300] + "\n+ " + s("new_string")[:300]
    elif name == "Write":
        d = s("file_path") + "\n" + s("content")[:400]
    elif name in ("Read", "NotebookEdit"):
        d = s("file_path")
    elif name == "WebSearch":
        d = s("query")
    elif name == "WebFetch":
        d = s("url") + ("\n" + s("prompt") if inp.get("prompt") else "")
    elif name in ("Grep", "Glob"):
        d = s("pattern") + (" in " + s("path") if inp.get("path") else "")
    else:
        try:
            d = json.dumps(inp, ensure_ascii=False, indent=1)
        except (TypeError, ValueError):
            d = str(inp)
    return d.strip()[:1000]


def result_of(block):
    """A tool result's text, trimmed for the chat."""
    c = block.get("content")
    if isinstance(c, list):
        c = "\n".join(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text")
    t = str(c or "").strip()
    return t if len(t) <= 800 else t[:800].rstrip() + "\n…"


FX_LABELS = {   # the browser's steps, in words
    "navigate": lambda i: "Opening " + str(i.get("url", "")) + " in Claude's Zen",
    "create_window": lambda i: "Opening " + str(i.get("url", "")) + " in Claude's Zen",
    "get_accessibility_snapshot": lambda i: "Reading the page",
    "get_content": lambda i: "Reading the page",
    "get_page_state": lambda i: "Looking at the page",
    "find": lambda i: "Looking for " + str(i.get("text") or i.get("query") or "something") + " on the page",
    "screenshot": lambda i: "Taking a screenshot of the page",
    "click": lambda i: "Clicking on the page",
    "type": lambda i: "Typing into the page",
    "press_key": lambda i: "Pressing " + str(i.get("key", "a key")),
    "scroll": lambda i: "Scrolling the page",
    "list_all_tabs": lambda i: "Looking at the open tabs",
    "get_tabs": lambda i: "Looking at its tabs",
    "attach_tab": lambda i: "Taking over a tab",
    "close_tab": lambda i: "Closing a tab",
    "wait_for": lambda i: "Waiting for the page",
    "diagnose": lambda i: "Checking the browser connection",
}


def card_of(block):
    """A tool_result whose call went through an approval -> {title, body, decision, ok}."""
    if block.get("type") != "tool_result":
        return None
    f = CACHE / f"decision-{block.get('tool_use_id', '')}.json"
    try:
        d = json.loads(f.read_text())
        f.unlink()
    except (OSError, ValueError):
        return None          # not one that asked you (auto-allowed reads and searches)
    return {"title": d.get("title", ""), "body": d.get("body", ""),
            "decision": d.get("choice", ""), "ok": not block.get("is_error", False)}


def ask_claude(messages, model, seed=None, env=None):
    last = messages[-1]
    if last.get("role") != "user":
        raise ValueError("last message is not from the user")
    prompt = text_of(last.get("content"))

    # One continuous session, whatever the chat shows (clearing it only clears the view).
    # A new one only when there is none yet, or it got too big: then it starts with the
    # end of the journal, and the notebook (always sent) carries the rest.
    st = load_state()
    resume = st.get("session_id") if session_ok(st.get("session_id")) else None
    if not resume and not prompt.lstrip().startswith("/"):   # a /command goes as it is
        tail = journal_tail()
        if tail:
            prompt = (f"(A new session. The end of your journal, for context:)\n{tail}\n\n"
                      f"(New message:)\n{prompt}")

    mcp, allowed, ask, denied, extra = run_config()
    # stream-json in and out: the prompt goes in on stdin, which stays open while Claude works,
    # so messages sent meanwhile join the run (inject); --replay-user-messages echoes each one
    # back when Claude has read it, so the bridge knows when nothing is left waiting.
    cmd = [CLAUDE, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
           "--replay-user-messages",
           "--append-system-prompt", SYSTEM + ("\n\n" + extra if extra else "") + "\n\n" + notebook() + "\n\n" + profile(),
           "--mcp-config", mcp, "--strict-mcp-config",
           "--permission-mode", "auto" if AM.approvals_mode() in ("risky", "never") else "default", "--settings", json.dumps({"permissions": {"ask": ask}}),
           "--permission-prompt-tool", "mcp__panacea__approve",
           "--allowedTools", *allowed, "--disallowedTools", *denied]
    if model and model not in ("claude", "default"):
        cmd += ["--model", model]
    if resume:
        cmd += ["--resume", resume]

    # Stream the run: every thinking block, remark and tool call goes to
    # live.json so the chat can show what Claude is doing while it works.
    live = {"busy": True, "steps": [], "started": time.time(), "at": last.get("at"), **META}
    STEPS[:] = list(seed or [])            # a co-op skill's panel rows stay at the top of the run
    live["steps"] = STEPS
    RUN["live"] = live
    write_live(live)
    out, tail = None, []
    errf = tempfile.TemporaryFile(mode="w+")   # a file, not a pipe: a full pipe would stall the run
    proc = subprocess.Popen(cmd, cwd=WORKDIR, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errf, text=True, env=env)
    with RUN_IO:
        RUN.update(proc=proc, stopped=False, open=True, pending=1, said=[], cancel=None)
        proc.stdin.write(_user_line(prompt))
        proc.stdin.flush()
    answers = []
    sid = resume
    tasks, last_type = set(), ""   # background tasks still running; the last event's type
    killer = threading.Timer(TIMEOUT, proc.kill) if TIMEOUT else None
    if killer:
        killer.start()
    try:
        for line in proc.stdout:
            tail = (tail + [line])[-5:]
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") in ("assistant", "user", "result"):
                last_type = ev.get("type")
            if ev.get("type") == "system" and ev.get("subtype") == "init":
                sid = ev.get("session_id") or sid
                record_model(model, ev.get("model"))
            elif ev.get("type") == "system" and ev.get("subtype") == "task_started" and ev.get("task_id"):
                tasks.add(ev["task_id"])   # a background agent/command: keep the run open for it
            elif ev.get("type") == "system" and ev.get("subtype") == "task_notification":
                if str(ev.get("status") or "") not in ("running", "pending"):
                    tasks.discard(ev.get("task_id"))
                    if not tasks and last_type == "result":
                        _idle_close(proc)   # done, and no turn came for it: let the run end
            elif ev.get("type") == "assistant":
                pid = ev.get("parent_tool_use_id")      # set: a subagent's step (grouped under its Agent row)
                if not pid:
                    RUN["turns"] = RUN.get("turns", 0) + 1
                    u = (ev.get("message") or {}).get("usage") or {}
                    if u.get("input_tokens") is not None:   # how full the context is (the chat's ring)
                        live["ctx"] = int(u.get("input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0) \
                            + int(u.get("cache_creation_input_tokens") or 0) + int(u.get("output_tokens") or 0)
                for block in (ev.get("message") or {}).get("content") or []:
                    if not pid and block.get("type") == "tool_use" and block.get("name") == "TodoWrite":
                        # Claude's plan: the chat shows its 2-4 phases, the tool calls folded into them
                        live["todos"] = [{"t": str(x.get("content", ""))[:200], "a": str(x.get("activeForm", ""))[:200],
                                          "s": str(x.get("status", ""))} for x in (block.get("input") or {}).get("todos") or []
                                         if isinstance(x, dict)][:12]
                        write_live(live)
                        continue
                    st = step_of(block)
                    if st:
                        if pid:
                            if st["k"] not in ("tool", "text"):
                                continue                     # a subagent's thinking stays out
                            st["p"] = pid                    # its tools and remarks: in its own row, never the thread
                        if st["k"] == "tool":
                            live["n"] = live.get("n", 0) + (0 if st.get("agent") else 1)
                            live["agents"] = live.get("agents", 0) + (1 if st.get("agent") else 0)
                        todos = live.get("todos") or []
                        if todos:                            # the phase it belongs to: the one in progress
                            ph = next((i for i, x in enumerate(todos) if x["s"] == "in_progress"),
                                      min(len(todos) - 1, sum(1 for x in todos if x["s"] == "completed")))
                            st["ph"] = ph
                        st["ts"] = round(time.time() - live["started"], 1)
                        STEPS.append(st)
                        if len(STEPS) > 60:      # in place: live["steps"] is STEPS (a long run stuttered the chat)
                            # only old tool steps go: your messages and Claude's remarks stay, so the
                            # chat can still show every exchange of a long turn (v52)
                            cut = len(STEPS) - 60
                            STEPS[:] = [x for i, x in enumerate(STEPS) if i >= cut or x.get("k") in ("you", "text", "card")][-300:]
                        write_live(live)
            elif ev.get("type") == "user":
                content = (ev.get("message") or {}).get("content") or []
                # a message of yours (the prompt, or one sent mid-run) echoed back: Claude has it
                # (a subagent's prompt also comes as a user message: not one of yours)
                if ev.get("parent_tool_use_id") and (isinstance(content, str) or not any(
                        isinstance(b, dict) and b.get("type") == "tool_result" for b in content)):
                    continue
                if isinstance(content, str) or any(isinstance(b, dict) and b.get("type") == "text" for b in content):
                    with RUN_IO:
                        RUN["pending"] = max(0, RUN["pending"] - 1)
                    continue
                # tool results: an approval you answered becomes a record of what happened
                for block in content:
                    card = card_of(block) if isinstance(block, dict) else None
                    if not card and isinstance(block, dict) and block.get("type") == "tool_result":
                        # any other tool: its result goes on its line (opened in the chat)
                        tid = block.get("tool_use_id", "")
                        for st in reversed(live["steps"]):
                            if st.get("k") == "tool" and st.get("id") == tid:
                                st.update({"done": True, "out": result_of(block), "err": bool(block.get("is_error"))})
                                if block.get("is_error"):
                                    live["nerr"] = live.get("nerr", 0) + 1
                                write_live(live)
                                break
                    if card:
                        CARDS.append(card)
                        live["cards"] = CARDS[-8:]
                        # the record takes the place of its own step, so the chat reads in
                        # order: Claude's text, what it ran (and how it went), more text...
                        tid = block.get("tool_use_id", "")
                        for i, st in enumerate(live["steps"]):
                            if st.get("k") == "tool" and st.get("id") == tid:
                                live["steps"][i] = {"k": "card", "id": tid, **card}
                                break
                        else:
                            live["steps"].append({"k": "card", "id": tid, **card})
                        write_live(live)
            elif ev.get("type") == "result":
                out = ev
                if ev.get("result"):
                    answers.append(str(ev.get("result")))
                # a message that came in after Claude's last tool step starts one more turn;
                # with nothing left waiting, close the input and let the run end
                # background agents die with the process: wait for them (their notification
                # starts a turn of its own, and that turn's result closes the run)
                with RUN_IO:
                    done = RUN["pending"] <= 0 and not tasks
                if done or ev.get("is_error"):
                    _close_input(proc)
        proc.wait()
    finally:
        if killer:
            killer.cancel()   # live.json is closed by do_POST, together with the reply
        _close_input(proc)
        RUN["proc"] = None
    if RUN["stopped"]:
        # stopped from the chat: keep the session so the next message carries on from here
        reply = "Stopped."
        if sid:
            save_state({"session_id": sid, "last_reply": reply})
        return reply
    if out is None:
        if TIMEOUT and proc.returncode in (-9, 137):
            raise subprocess.TimeoutExpired(cmd, TIMEOUT)
        errf.seek(0)
        err = errf.read()
        raise RuntimeError((err or "".join(tail) or "no output from claude").strip()[:400])
    if out.get("is_error"):
        raise RuntimeError(str(out.get("result") or out.get("subtype"))[:400])
    # more than one turn (a message arrived after the last tool step): one reply, in order
    reply = "\n\n---\n\n".join(answers) if len(answers) > 1 else out.get("result", "")
    save_state({"session_id": out.get("session_id"), "last_reply": reply})
    return reply


# ----------------------------------------------------------------- other labs (Codex, ACP agents) + co-op skills
# docs/PROVIDERS.md. Claude keeps its own path (ask_claude above); everything else goes through providers.py and
# is shown in the chat with the SAME live.json / approval.json formats.
LABSTATE = STATE.with_name("labs.json")          # per-lab session ids + the lab that answered last


def load_labs():
    try:
        return json.loads(LABSTATE.read_text())
    except (OSError, ValueError):
        return {}


def save_labs(d):
    tmp = LABSTATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d))
    os.replace(tmp, LABSTATE)


def _sid(x):
    return re.sub(r"[^A-Za-z0-9_-]", "_", str(x))[:80]


def record_model(alias, resolved):
    """The claude CLI says which model an alias really is (system/init): kept for panacea-ai's readable names (Opus 5.5)."""
    alias = str(alias or "")
    resolved = re.sub(r"\[.*?\]$", "", str(resolved or ""))
    if alias not in ("opus", "sonnet", "haiku") or not re.match(r"^claude-" + alias + r"-", resolved):
        return
    path = HOME / ".cache" / "panacea-ai" / "claude-resolved.json"
    try:
        cur = json.loads(path.read_text()) if path.exists() else {}
        if cur.get(alias) != resolved:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({**cur, alias: resolved}))
    except (OSError, ValueError):
        pass


class LiveSink:
    """What a non-Claude lab shows in the chat: remarks, tool rows, the plan and approval cards, all written to
    live.json in the format the island already renders for Claude."""
    def __init__(self, live):
        self.live, self.cur, self.cur_think, self.last = live, None, None, 0.0

    @property
    def stopped(self):
        return RUN["stopped"]

    def _ts(self):
        return round(time.time() - self.live["started"], 1)

    def _write(self, force=False):
        now = time.time()
        if force or now - self.last > 0.15:
            self.last = now
            write_live(self.live)

    def say(self, t):
        t = t.strip()
        if not t:
            return
        if self.cur is None:
            self.nseg = getattr(self, "nseg", 0) + 1       # stable id: the chat keeps a growing remark as one step
            self.cur = {"k": "text", "t": "", "ts": self._ts(), "id": "r%d-%d" % (int(self.live.get("started", 0)), self.nseg)}
            STEPS.append(self.cur)
        self.cur["t"] = t[:4000]
        self._write()

    def say_end(self):
        if self.cur is not None:
            self._write(True)
        self.cur = None

    def think(self, t):
        if not t.strip():
            return
        if self.cur_think is None:
            self.cur_think = {"k": "think", "t": ""}
            STEPS.append(self.cur_think)
        self.cur_think["t"] = t.strip()[-600:]
        self._write()

    def tool(self, tid, label, detail="", name="tool"):
        self.say_end()
        self.cur_think = None
        STEPS.append({"k": "tool", "n": name, "t": str(label)[:300], "id": _sid(tid), "d": str(detail)[:1000],
                      "done": False, "ts": self._ts()})
        self.live["n"] = self.live.get("n", 0) + 1
        self._write(True)

    def tool_call(self, tid, name, inp, title=""):
        """A tool call in Claude's own vocabulary (providers.normalize_call): the very same step Claude's would be."""
        inp = inp if isinstance(inp, dict) else {}
        self.tool(tid, label_of(name, inp), detail_of(name, inp), name)

    def tool_update(self, tid, name, inp, title=""):
        tid = _sid(tid)
        inp = inp if isinstance(inp, dict) else {}
        for st in reversed(STEPS):
            if st.get("id") == tid and st.get("k") == "tool":
                st.update({"n": name, "t": label_of(name, inp)[:300], "d": detail_of(name, inp)})
                break
        self._write(True)

    def tool_done(self, tid, out="", err=False):
        tid = _sid(tid)
        for st in reversed(STEPS):
            if st.get("id") == tid and st.get("k") in ("tool", "card"):
                if st["k"] == "tool":
                    st.update({"done": True, "out": str(out)[:800], "err": bool(err)})
                else:
                    st["ok"] = not err
                if err:
                    self.live["nerr"] = self.live.get("nerr", 0) + 1
                break
        self._write(True)

    def plan(self, todos):
        self.live["todos"] = todos
        self._write(True)

    def approve(self, name, inp, tuid="", why=""):
        """The island's approval card (and notification) for this lab. -> allow | deny | timeout."""
        tid = _sid(tuid)
        why = why or next((st.get("t", "") for st in reversed(STEPS) if st.get("k") == "text"), "")
        inp = dict(inp)
        if why and not inp.get("description"):
            inp["description"] = why
        res = AM.ask(name, inp, tid, dict(META))
        choice = "allow" if res.get("behavior") == "allow" else ("timeout" if "No answer" in str(res.get("message")) else "deny")
        title, body, _ = AM.describe(name, inp)
        try:
            f = CACHE / f"decision-{tid}.json"
            if f.exists():
                choice = json.loads(f.read_text()).get("choice") or choice
                f.unlink()
        except (OSError, ValueError):
            pass
        card = {"title": title, "body": str(body)[:300], "decision": choice, "ok": True}
        CARDS.append(card)
        self.live["cards"] = CARDS[-8:]
        for i, st in enumerate(STEPS):
            if st.get("k") == "tool" and st.get("id") == tid:
                STEPS[i] = {"k": "card", "id": tid, **card}
                break
        else:
            STEPS.append({"k": "card", "id": tid, **card})
        self._write(True)
        return "allow" if choice == "allow" else "deny"


class _ProcShim:
    """Lets interrupt() / the stop button treat a provider's agent like Claude's process."""
    def __init__(self, provider):
        self.p = provider
    def _proc(self):
        return getattr(getattr(self.p, "rpc", None), "proc", None)
    def poll(self):
        pr = self._proc()
        return None if pr is None else pr.poll()
    def send_signal(self, sig):
        pass                                          # the agent is asked to cancel through RUN["cancel"]
    def kill(self):
        pr = self._proc()
        if pr and pr.poll() is None:
            pr.kill()


def mcp_for_acp():
    """The tools every model gets, as MCP servers: the browser and the notebook, only the ones switched on."""
    ab, out = P.abilities(), []
    if ab["web"] and CLAUDEZILLA.exists():
        cz = json.loads(run_config()[0]).get("mcpServers", {}).get("claudezilla")
        if cz:
            out.append({"name": "claudezilla", "command": cz["command"], "args": cz["args"],
                        "env": [{"name": k, "value": str(v)} for k, v in (cz.get("env") or {}).items()]})
    if ab["notebook"]:
        out.append({"name": "panacea-notebook", "command": sys.executable or "/usr/bin/python3",
                    "args": ["-I", str(HERE / "notebook-mcp.py")], "env": []})
    return out


def new_live(at):
    live = {"busy": True, "steps": [], "started": time.time(), "at": at, **META}
    STEPS[:] = []
    live["steps"] = STEPS
    RUN["live"] = live
    RUN["turns"] = RUN.get("turns", 0) + 1
    write_live(live)
    return live


def lab_prompt(prompt, lab, resume, prev_lab):
    """A new session (or another lab answered last): it starts with the system brief and the end of the journal."""
    if resume and prev_lab == lab:
        return prompt
    ab = P.abilities()
    head = SYSTEM + ("\n\n" + notebook() if ab["notebook"] else "") + "\n\n" + profile()
    tail = journal_tail(6000)
    return (f"<instructions>\n{head}\n</instructions>\n\n"
            + (f"(The end of your shared journal, for context:)\n{tail}\n\n" if tail else "")
            + f"(New message:)\n{prompt}")


def ask_other(prompt, lab, model, live):
    """One chat turn on a non-Claude lab -> reply. Raises ProviderError."""
    labs_st = load_labs()
    prev = labs_st.get("last_lab")
    sess = (labs_st.get("sessions") or {}).get(lab)
    order = P.credentials(lab)
    sink = LiveSink(live)
    last_err = None
    for i, cred in enumerate(order):
        provider = P.make(lab, cred)
        RUN.update(proc=_ProcShim(provider), stopped=False, open=False, pending=0, said=[], cancel=provider.cancel)
        try:
            reply, new_sess = provider.run_turn(lab_prompt(prompt, lab, sess, prev), model, sess, sink,
                                                mcp=mcp_for_acp() if isinstance(provider, (P.AcpProvider, P.CodexProvider)) else [])
        except P.ProviderError as e:
            last_err = e
            if e.kind in ("signedOut", "credits", "badKey") and i + 1 < len(order):
                sink.say(f"{P.lab_name(lab)}'s {cred} didn't work ({e.kind}); trying the {order[i + 1]}.")
                sink.say_end()
                continue
            raise
        finally:
            RUN["proc"] = None
        st = load_labs()
        st.setdefault("sessions", {})[lab] = new_sess
        save_labs(st)
        return reply
    raise last_err


def claude_env():
    """Account first (as today) unless Settings > AI says key first and there is one in the keyring."""
    if P.use_first() != "key":
        return None
    k = P.key_of("claude")
    return dict(os.environ, ANTHROPIC_API_KEY=k) if k else None


def run_chat(msgs, req_model, at):
    """One chat turn, routed to the lab in the model id (a bare opus/sonnet/haiku is Claude, as ever).
    -> (answer, meta) where meta carries lab, model, switched and err for the island."""
    lab, model = P.split_model(req_model)
    META.update(lab=lab, labName=P.lab_name(lab), model=model)
    # who answers goes into live.json FIRST, before the journal, profile, credentials or any CLI start-up: the island's
    # thinking line, card and marks read it, and must never see an older (or default) lab
    RUN["live"] = {"busy": True, "steps": [], "started": time.time(), "at": at, **META}
    STEPS[:] = []
    RUN["live"]["steps"] = STEPS
    write_live(RUN["live"])
    prev = load_labs().get("last_lab") or ("claude" if load_state().get("session_id") else None)
    meta = {"lab": lab, "labName": P.lab_name(lab), "model": model,
            "switched": {"from": prev, "fromName": P.lab_name(prev), "to": lab, "toName": P.lab_name(lab)} if prev and prev != lab else None,
            "err": None}
    text = text_of(msgs[-1].get("content"))
    seed, after, versus = None, None, None
    live = None
    sk = SK.parse(text)
    if sk:                                       # the central registry: a skill works the same on every model
        skill, name, args = sk
        if not args and skill["mode"] != "prompt":
            return f"Usage: /{name} {skill['argument-hint']}", meta
        if skill["mode"] == "prompt":
            text = SK.expand(skill, args)
        else:
            live = new_live(at)
            sink = LiveSink(live)
            panel = skill["models"] or SK.default_panel()
            if skill["mode"] == "second-opinion":
                panel = [m for m in panel if P.split_model(m)[0] != lab][:1]
                after = (panel, args)
                text = SK.expand(skill, args)
            else:
                results = SK.run_panel(SK.expand(skill, args), panel, sink)
                if skill["mode"] == "versus":
                    versus = SK.versus_reply(results)
                else:
                    text = SK.synthesis_prompt(SK.expand(skill, args), results)
                    seed = list(STEPS)
    if versus is not None:
        return versus, meta
    msgs2 = msgs[:-1] + [{**msgs[-1], "content": text}]
    try:
        if lab == "claude":
            try:
                answer = ask_claude(msgs2, model, seed=seed, env=claude_env())
            except RuntimeError as e:
                # signed out / over its limit on the account and there is a key: try the key once
                if P.classify(str(e)) in ("signedOut", "credits") and P.use_first() != "key" and P.key_of("claude"):
                    answer = ask_claude(msgs2, model, seed=seed, env=dict(os.environ, ANTHROPIC_API_KEY=P.key_of("claude")))
                else:
                    raise
        else:
            live = live or new_live(at)
            answer = ask_other(text_of(msgs2[-1].get("content")), lab, model, live)
    except P.ProviderError as e:
        meta["err"] = {"kind": e.kind, "lab": e.lab, "labName": P.lab_name(e.lab), "detail": e.detail}
        return P.sentence(e.kind, e.lab) or f"{P.lab_name(e.lab)} error: {e.detail}", meta
    except RuntimeError as e:
        kind = P.classify(str(e))
        meta["err"] = {"kind": kind, "lab": lab, "labName": P.lab_name(lab), "detail": str(e)[:300]}
        return (P.sentence(kind, lab) if kind != "other" else f"{P.lab_name(lab)} bridge error: {e}"), meta
    if after and after[0] and not RUN["stopped"]:          # second-opinion: another lab checks the answer
        sink = LiveSink(RUN.get("live") or live or new_live(at))
        q = f"Question: {after[1]}\n\nAnswer given by {P.lab_name(lab)}:\n{answer}\n\nCheck this answer: say what is right, what is wrong or missing, in a few lines."
        sink.tool("panel-" + after[0][0], "Asking " + SK.label(after[0][0]) + " to check", q[:600], "panel")
        txt, err = SK.ask_one(after[0][0], q)
        sink.tool_done("panel-" + after[0][0], txt or P.sentence(err, P.split_model(after[0][0])[0]), bool(err))
        if txt:
            answer += f"\n\n---\n\n**Second opinion, {SK.label(after[0][0])}:**\n\n{txt}"
    # the lab that answered last, for "Switched to X" and for the next turn's handoff
    st = load_labs()
    st["last_lab"] = lab
    save_labs(st)
    return answer, meta



class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path.rstrip("/") == "/v1/interrupt":
            if not secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer " + TOKEN):
                return self.reply(401, {"error": "bad token"})
            return self.reply(200, {"stopped": interrupt() or close_stale_run()})
        if self.path.rstrip("/") == "/v1/inject":
            if not secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer " + TOKEN):
                return self.reply(401, {"error": "bad token"})
            try:
                n = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(min(n, 1024 * 1024)) or b"{}")
                text = str(body.get("text", ""))
                files = [str(f) for f in body.get("files") or [] if os.path.isfile(os.path.expanduser(str(f)))]
            except (ValueError, AttributeError):
                return self.reply(400, {"error": "bad request"})
            ok = inject(with_files(text, files))
            if ok:
                # your bubble, where it went into the run: the text, and the files as thumbnails
                st_you = {"k": "you", "t": text[:4000], "f": "\n".join(files)}
                lv = RUN.get("live") or {}
                if lv.get("started"):
                    st_you["ts"] = round(time.time() - lv["started"], 1)   # the chat times the new stretch from here
                STEPS.append(st_you)
                RUN.setdefault("said", []).append(with_files(text, files))
                if RUN.get("live"):
                    write_live(RUN["live"])
            return self.reply(200, {"injected": ok})
        if self.path.rstrip("/") not in ("/v1/chat/completions", "/chat/completions"):
            return self.reply(404, {"error": "not found"})
        if not secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer " + TOKEN):
            return self.reply(401, {"error": "bad token"})
        at, msgs, meta = None, [], {"lab": "claude", "labName": "Claude", "model": "", "switched": None, "err": None}
        try:
            n = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(min(n, 50 * 1024 * 1024)))
            msgs = req.get("messages") or []
            at = (msgs[-1] if msgs else {}).get("at")
            with LOCK:
                CARDS.clear()
                answer, meta = run_chat(msgs, req.get("model", ""), at)
        except subprocess.TimeoutExpired:
            answer = "Claude took too long (over 10 minutes) and was stopped."
        except Exception as e:
            answer = f"Claude bridge error: {e}"
        # The reply also goes to live.json, tagged with the message it answers
        # ("at", set by the chat). If the chat page was closed meanwhile (you left
        # it, or answered an approval from the notification), its request died
        # with it; the chat picks the reply up from here when it opens again.
        # kept with the reply: the whole timeline as the chat showed it while Claude worked -
        # remarks, the tools it ran (with what they returned) and the actions you approved -
        # so nothing changes when it finishes (the last remark is usually the reply itself,
        # so it's left out)
        timeline = [st for st in STEPS if st.get("k") in ("text", "tool", "card", "you")]
        if msgs and not meta.get("err") and not str(answer).startswith(("Claude bridge error", "Claude took too long")):
            said = "".join(f"\n\n(While Claude worked:) {t}" for t in RUN.get("said", []))
            journal_add(text_of(msgs[-1].get("content")) + said, answer,
                        [st.get("t", "") for st in STEPS if st.get("k") == "tool"], who=meta.get("labName") or "Claude")
        if timeline and timeline[-1].get("k") == "text" and not timeline[-1].get("p") and answer.strip().startswith(timeline[-1]["t"][:200]):
            timeline.pop()
        # with it: the run's plan, how long it took, how many steps (the chat's summary row) and the context size
        lv = RUN.get("live") or {}
        run = {"todos": lv.get("todos") or [], "n": lv.get("n", 0), "nerr": lv.get("nerr", 0), "agents": lv.get("agents", 0),
               "secs": round(time.time() - lv["started"], 1) if lv.get("started") else None, "ctx": lv.get("ctx")}
        write_live({"busy": False, "steps": [],
                    "last": {"at": at, "answer": answer, "cards": CARDS[-8:], "timeline": timeline[-200:], "run": run,
                             "lab": meta["lab"], "labName": meta["labName"], "model": meta["model"],
                             "switched": meta["switched"], "err": meta["err"]}})
        self.reply(200, {"object": "chat.completion",
                         "choices": [{"index": 0, "finish_reason": "stop",
                                      "message": {"role": "assistant", "content": answer}}],
                         "panacea": {k: meta[k] for k in ("lab", "labName", "model", "switched", "err")}})


if __name__ == "__main__":
    threading.Thread(target=profile, daemon=True).start()   # fresh machine profile at startup
    threading.Thread(target=commands_loop, daemon=True).start()
    close_stale_run()
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
