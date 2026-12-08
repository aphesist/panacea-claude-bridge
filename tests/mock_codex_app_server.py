#!/usr/bin/env python3
"""A tiny mock `codex app-server` (JSON-RPC lite, no jsonrpc field). Words in the prompt: cmd -> a command that needs
approval; auth -> a turn that fails with codexErrorInfo unauthorized; otherwise streams an agentMessage."""
import json, sys, threading, time
def send(o): sys.stdout.write(json.dumps(o) + "\n"); sys.stdout.flush()
WAIT = {}
def turn(tid, text):
    time.sleep(0.05)
    send({"method": "turn/started", "params": {"threadId": tid, "turn": {"id": "t1"}}})
    tail = text.split("(New message:)")[-1]
    if "auth" in tail:
        send({"method": "error", "params": {"error": {"message": "401 Unauthorized", "codexErrorInfo": "unauthorized"}, "willRetry": False}})
        return send({"method": "turn/completed", "params": {"threadId": tid, "turn": {"id": "t1", "status": "failed", "error": {"message": "401 Unauthorized", "codexErrorInfo": "unauthorized"}}}})
    if "cmd" in tail:
        send({"method": "item/started", "params": {"item": {"type": "commandExecution", "id": "c1", "command": "touch /tmp/mock-codex"}}})
        ev = threading.Event(); WAIT["a1"] = (ev, {})
        send({"id": "a1", "method": "item/commandExecution/requestApproval", "params": {"itemId": "c1", "command": "touch /tmp/mock-codex", "threadId": tid, "turnId": "t1"}})
        ev.wait(60)
        d = WAIT["a1"][1].get("result", {}).get("decision")
        send({"method": "item/completed", "params": {"item": {"type": "commandExecution", "id": "c1", "status": "completed" if d == "accept" else "declined", "aggregatedOutput": d}}})
    if "steps" in tail:
        send({"method": "item/started", "params": {"item": {"type": "webSearch", "id": "w1", "query": "qml tooltip"}}})
        send({"method": "item/completed", "params": {"item": {"type": "webSearch", "id": "w1", "status": "completed"}}})
        ch = [{"path": "/tmp/proj/b.py", "kind": {"type": "update"}, "diff": "@@\n-old line\n+new line\n"}]
        send({"method": "item/started", "params": {"item": {"type": "fileChange", "id": "f1", "changes": ch}}})
        send({"method": "item/completed", "params": {"item": {"type": "fileChange", "id": "f1", "changes": ch, "status": "completed"}}})
    for w in ("Codex ", "says: ", tail.strip()[-80:]):
        send({"method": "item/agentMessage/delta", "params": {"itemId": "m1", "delta": w}}); time.sleep(0.02)
    send({"method": "turn/completed", "params": {"threadId": tid, "turn": {"id": "t1", "status": "completed"}}})
for line in sys.stdin:
    m = json.loads(line)
    if "method" not in m:
        if m.get("id") in WAIT: WAIT[m["id"]][1].update(m); WAIT[m["id"]][0].set()
        continue
    i, meth, p = m.get("id"), m["method"], m.get("params") or {}
    if meth == "initialize": send({"id": i, "result": {"userAgent": "mock"}})
    elif meth in ("thread/start", "thread/resume"): send({"id": i, "result": {"thread": {"id": p.get("threadId") or "th-1"}}})
    elif meth == "turn/start":
        send({"id": i, "result": {"turn": {"id": "t1"}}})
        threading.Thread(target=turn, args=(p["threadId"], p["input"][0]["text"]), daemon=True).start()
    elif meth == "turn/interrupt": send({"id": i, "result": {}})
    elif i is not None: send({"id": i, "error": {"code": -32601, "message": "no"}})
