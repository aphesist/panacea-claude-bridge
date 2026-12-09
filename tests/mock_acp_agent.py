#!/usr/bin/env python3
"""A tiny mock ACP agent for the bridge tests (no model, no network). Behaviour is chosen by words in the prompt:
  steps   -> Grok-style calls (grep, read_file, run_terminal_command, glob, list_dir, web_search, web_fetch, edit_file with a
             diff, an unknown tool that fails): the bridge must show them as Claude-shaped steps. MOCK_ASKREAD=1: the agent
             also asks permission for reads (to test the approval policy)
  tool    -> a read-only `echo` command (no card)      write -> an edit that asks permission      danger -> `rm -r x` (always asks)
  auth    -> JSON-RPC error -32000 (signed out)         quota -> an out-of-credits error            slow -> waits until session/cancel
  anything else -> streams "Echo[model] ..." in chunks. MOCK_NAME labels it; MOCK_LOAD=1 advertises session/load;
  MOCK_AUTHMETHODS=1 requires authenticate; the reply says key=yes/no for the key env var, so key handling can be checked."""
import json, os, sys, time, threading

NAME, SESS, MODEL, CANCEL = os.environ.get("MOCK_NAME", "mock"), {}, {}, threading.Event()
def log(line):
    with open(os.environ.get("MOCK_LOG", "/dev/null"), "a") as f: f.write(line + "\n")
log("argv " + json.dumps(sys.argv[1:]))
def send(o): sys.stdout.write(json.dumps({"jsonrpc": "2.0", **o}) + "\n"); sys.stdout.flush()
def upd(sid, u): send({"method": "session/update", "params": {"sessionId": sid, "update": u}})
WAIT = {}
def ask_perm(sid, tc, kinds=("allow_once", "reject_once")):
    rid = "p%d" % int(time.time() * 1000)
    ev = threading.Event(); WAIT[rid] = (ev, {})
    send({"id": rid, "method": "session/request_permission", "params": {"sessionId": sid, "toolCall": tc,
          "options": [{"optionId": "ok", "name": "Allow", "kind": "allow_once"}, {"optionId": "no", "name": "Reject", "kind": "reject_once"}]}})
    ev.wait(60)
    r = WAIT[rid][1].get("result", {}).get("outcome", {})
    return r.get("optionId") if r.get("outcome") == "selected" else None

def prompt(i, p):
    sid, text = p["sessionId"], p["prompt"][0]["text"]
    low = text.lower()
    if "auth" in low.split("(new message:)")[-1]:
        return send({"id": i, "error": {"code": -32000, "message": "Authentication required"}})
    if "quota" in low.split("(new message:)")[-1]:
        return send({"id": i, "error": {"code": -32603, "message": "Quota exceeded: out of credits"}})
    tail = text.split("(New message:)")[-1].strip()
    ERR = {"ratelimit": (-32603, "Rate limit exceeded (429): too many requests"), "ctxlong": (-32603, "prompt is too long: exceeds the maximum context length"),
           "nomodel": (-32602, "Model gemini-9 not found or not available on your plan"), "tokenexp": (-32603, "OAuth token expired and the refresh failed"),
           "tooslow": (-32603, "request timed out after 60s")}
    for k, (c, msg) in ERR.items():
        if k in tail.split():
            return send({"id": i, "error": {"code": c, "message": msg}})
    if "crash" in tail.split():
        sys.stderr.write("panic: boom\n"); sys.stderr.flush(); os._exit(3)
    if "slow" in tail:
        upd(sid, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "working..."}})
        CANCEL.wait(30)
        return send({"id": i, "result": {"stopReason": "cancelled"}})
    if tail.split()[:1] in (["deltas"], ["cumul"], ["interleave"]):
        mode = tail.split()[0]
        def stream(txt):
            words = txt.split(" "); acc = ""
            for n, wd in enumerate(words):
                piece = wd + (" " if n < len(words) - 1 else "")
                acc += piece
                upd(sid, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": acc if mode == "cumul" else piece}}); time.sleep(0.05)
        stream("I will look at the bridge state first and then report back to you.")
        if mode == "interleave":
            tc = {"toolCallId": "il1", "title": "ls", "kind": "execute", "status": "pending", "rawInput": {"command": "ls /tmp"}}
            upd(sid, {"sessionUpdate": "tool_call", **tc}); ask_perm(sid, tc)
            upd(sid, {"sessionUpdate": "tool_call_update", "toolCallId": "il1", "status": "completed", "content": [{"type": "content", "content": {"type": "text", "text": "ok"}}]})
        else:
            upd(sid, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": ""}})
        stream("The bridge is fine and nothing crashed since it started this morning, as expected.")
        return send({"id": i, "result": {"stopReason": "end_turn"}})
    upd(sid, {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "thinking about it"}})
    upd(sid, {"sessionUpdate": "plan", "entries": [{"content": "step one", "status": "in_progress", "priority": "high"}]})
    for key, kind, raw in (("tool", "execute", {"command": "echo hi"}), ("write", "edit", {"path": "/tmp/mock-x.txt"}), ("danger", "execute", {"command": "rm -r /tmp/mock-x"})):
        if key in tail.split():
            upd(sid, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "I will use a tool."}})
            tc = {"toolCallId": "tc:" + key, "title": raw.get("command") or "Edit " + raw["path"], "kind": kind, "status": "pending", "rawInput": raw}
            upd(sid, {"sessionUpdate": "tool_call", **tc})
            if key != "tool" or "ask" in tail:
                ch = ask_perm(sid, tc)
            else:
                ch = ask_perm(sid, tc)       # real agents ask for execute even for echo; the bridge's policy auto-allows read-only
            st = "completed" if ch == "ok" else "failed"
            upd(sid, {"sessionUpdate": "tool_call_update", "toolCallId": tc["toolCallId"], "status": st,
                      "content": [{"type": "content", "content": {"type": "text", "text": "ran" if ch == "ok" else "refused"}}]})
    if "steps" in tail.split():
        diff = [{"type": "diff", "path": "/tmp/proj/a.py", "oldText": "old line", "newText": "new line"}]
        askread = bool(os.environ.get("MOCK_ASKREAD"))
        for tid, kind, title, raw, ask, content in (
                ("g1", "search", "grep", {"pattern": "def foo", "path": "/tmp/proj", "glob": "*.py"}, askread, None),
                ("g2", "read", "read_file", {"target_file": "/tmp/proj/a.py", "offset": 1, "limit": 50}, askread, None),
                ("g3", "execute", "run_terminal_command", {"command": "ls -la /tmp/proj"}, True, None),
                ("g4", "search", "glob", {"pattern": "**/*.qml"}, askread, None),
                ("g5", "other", "list_dir", {"path": "/tmp/proj"}, askread, None),
                ("g6", "other", "web_search", {"query": "quickshell tooltip"}, askread, None),
                ("g7", "fetch", "web_fetch", {"url": "https://example.com/x"}, askread, None),
                ("g8", "edit", "edit_file", {"path": "/tmp/proj/a.py"}, True, diff),
                ("g9", "other", "mystery_tool", {"widget": "frobnicate"}, False, None)):
            tc = {"toolCallId": tid, "title": title, "kind": kind, "status": "pending", "rawInput": raw}
            if content:
                tc["content"] = content
            upd(sid, {"sessionUpdate": "tool_call", **tc})
            ch = ask_perm(sid, tc) if ask else "ok"
            bad = tid == "g9" or ch != "ok"
            upd(sid, {"sessionUpdate": "tool_call_update", "toolCallId": tid, "status": "failed" if bad else "completed",
                      "content": [{"type": "content", "content": {"type": "text", "text": "boom" if tid == "g9" else "refused" if ch != "ok" else "result of " + title}}]})
    for w in ("Echo[%s/%s] " % (NAME, MODEL.get(sid) or "default"), "key=%s " % ("yes" if os.environ.get("MOCK_KEYVAR") else "no"),
              "fresh=%s " % ("no" if "(New message:)" not in text else "yes"), tail[-120:]):
        upd(sid, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": w}}); time.sleep(0.02)
    send({"id": i, "result": {"stopReason": "end_turn"}})

for line in sys.stdin:
    m = json.loads(line)
    if "method" not in m:
        if m.get("id") in WAIT: WAIT[m["id"]][1].update(m); WAIT[m["id"]][0].set()
        continue
    i, meth, p = m.get("id"), m["method"], m.get("params") or {}
    if meth == "initialize":
        r = {"protocolVersion": 1, "agentCapabilities": {"loadSession": bool(os.environ.get("MOCK_LOAD"))}, "authMethods": []}
        if os.environ.get("MOCK_AUTHMETHODS"): r["authMethods"] = [{"id": "oauth-personal", "name": "Google"}, {"id": "gemini-api-key", "name": "Key"}]
        send({"id": i, "result": r})
    elif meth == "authenticate":
        with open(os.environ.get("MOCK_LOG", "/dev/null"), "a") as f: f.write("authenticate " + p.get("methodId", "") + "\n")
        send({"id": i, "result": {}})
    elif meth == "session/new":
        log("session/new mcpServers=" + json.dumps([x.get("name") for x in p.get("mcpServers") or []]))
        sid = "s-%s-%d" % (NAME, int(time.time() * 1000)); SESS[sid] = 1
        send({"id": i, "result": {"sessionId": sid}})
    elif meth == "session/load":
        if p["sessionId"] in SESS or os.environ.get("MOCK_LOAD"):
            upd(p["sessionId"], {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "REPLAYED HISTORY"}})
            send({"id": i, "result": {}})
        else: send({"id": i, "error": {"code": -32602, "message": "unknown session"}})
    elif meth in ("session/set_model", "session/set_config_option"):
        MODEL[p["sessionId"]] = p.get("modelId") or p.get("value"); send({"id": i, "result": {}})
    elif meth == "session/prompt":
        threading.Thread(target=prompt, args=(i, p), daemon=True).start()
    elif meth == "session/cancel":
        CANCEL.set()
    elif i is not None:
        send({"id": i, "error": {"code": -32601, "message": "no"}})
