#!/usr/bin/env python3
"""The island notebook as an MCP server (stdio), so every model, not only Claude, can keep it.

Tools: notebook_read, notebook_write (replace the whole notebook, atomically), journal_search (the logged exchanges).
Same files Claude edits directly: ~/.local/share/panacea-claude/notebook/{notebook.md,journal/}.
"""
import json, os, pathlib, sys

NOTES = pathlib.Path.home() / ".local/share/panacea-claude/notebook"
NB, JR = NOTES / "notebook.md", NOTES / "journal"
TOOLS = [
    {"name": "notebook_read", "description": "Read your working notebook (kept across cleared chats).",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "notebook_write", "description": "Replace the notebook with this full text. Keep it short and tidy (under ~150 lines).",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"name": "journal_search", "description": "Search the log of past exchanges for a word or phrase.",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
]


def call(name, a):
    NOTES.mkdir(parents=True, exist_ok=True)
    if name == "notebook_read":
        return NB.read_text() if NB.exists() else ""
    if name == "notebook_write":
        t = str(a.get("text", ""))[:40000]
        tmp = NB.with_suffix(".tmp")
        tmp.write_text(t)
        os.replace(tmp, NB)
        return "saved"
    if name == "journal_search":
        q, hits = str(a.get("query", "")).lower(), []
        for f in sorted(JR.glob("*.md"))[-3:]:
            for blk in f.read_text().split("\n## "):
                if q and q in blk.lower():
                    hits.append(blk[:1200])
        return "\n\n---\n\n".join(hits[-6:]) or "no matches"
    raise ValueError("unknown tool")


def send(o):
    sys.stdout.write(json.dumps(o) + "\n")
    sys.stdout.flush()


def main():
    for line in sys.stdin:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        mid, method = m.get("id"), m.get("method")
        if mid is None:
            continue
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": (m.get("params") or {}).get("protocolVersion", "2025-06-18"),
                  "capabilities": {"tools": {}}, "serverInfo": {"name": "panacea-notebook", "version": "1"}}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            p = m.get("params") or {}
            try:
                send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": call(p.get("name", ""), p.get("arguments") or {})}]}})
            except Exception as e:
                send({"jsonrpc": "2.0", "id": mid, "result": {"isError": True, "content": [{"type": "text", "text": str(e)}]}})
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": mid, "result": {}})
        else:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "method not found"}})


if __name__ == "__main__":
    main()
