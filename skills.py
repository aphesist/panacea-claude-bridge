"""One skill registry for the island chat, for every model.

A skill is a Markdown file in ~/.config/panacea-ai/skills/NAME.md (plus the built-ins below; a file with the same
name wins):

    ---
    description: one line for the / picker
    argument-hint: <question>
    mode: prompt | counsel | versus | second-opinion       (default prompt)
    models: claude:opus, openai:, gemini:                  (co-op panel; empty = every connected lab)
    ---
    The prompt. $ARGUMENTS is what the owner typed after /name.

`prompt` skills are expanded by the bridge into the message and run on whatever model is selected (Claude, Codex,
Gemini...: the translation per provider is just "it is the prompt"; tools and MCP are the same for every lab).
Co-op skills run SUB-TURNS on other labs through Provider.ask_once (no tools, no approvals, nothing in anyone's
history) and then either hand the answers to the selected model to synthesise (counsel, second-opinion) or show
them side by side (versus). Claude Code's own commands (/compact, /context ...) are not in this registry and pass
through to Claude unchanged.
"""
import concurrent.futures, os, pathlib, re

import providers as P

DIR = P.CONF / "skills"

BUILTIN = {
    "counsel": {"description": "Ask several models, then one synthesises", "argument-hint": "<question>", "mode": "counsel",
                "body": "$ARGUMENTS"},
    "versus": {"description": "Ask several models, see each answer side by side", "argument-hint": "<question>", "mode": "versus",
               "body": "$ARGUMENTS"},
    "second-opinion": {"description": "Answer, then another model checks the answer", "argument-hint": "<question>",
                       "mode": "second-opinion", "body": "$ARGUMENTS"},
    "tldr": {"description": "Summarise in a few lines", "argument-hint": "<text or path>", "mode": "prompt",
             "body": "Summarise this in at most five short lines. If it is a path or URL, read it first.\n\n$ARGUMENTS"},
    "eli5": {"description": "Explain it simply", "argument-hint": "<topic>", "mode": "prompt",
             "body": "Explain this in plain words, as to someone who has never heard of it, with one small example.\n\n$ARGUMENTS"},
}

FM = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n?(.*)$", re.S)


def load():
    """name -> {description, argument-hint, mode, models[], body}. Built-ins first, files override."""
    reg = {k: dict(v) for k, v in BUILTIN.items()}
    try:
        files = sorted(DIR.glob("*.md"))
    except OSError:
        files = []
    for f in files:
        try:
            t = f.read_text()
        except OSError:
            continue
        m = FM.match(t)
        meta, body = {}, t
        if m:
            body = m.group(2)
            for ln in m.group(1).splitlines():
                if ":" in ln:
                    k, v = ln.split(":", 1)
                    meta[k.strip().lower()] = v.strip().strip("\"'")
        reg[f.stem] = {"description": meta.get("description", ""), "argument-hint": meta.get("argument-hint", ""),
                       "mode": meta.get("mode", "prompt"), "models": meta.get("models", ""), "body": body.strip() or "$ARGUMENTS"}
    for v in reg.values():
        v["models"] = [x.strip() for x in str(v.get("models") or "").split(",") if x.strip()]
    return reg


def picker_entries():
    """For the chat's / picker (commands.json): the same shape as Claude Code's own commands."""
    return [{"name": n, "description": v["description"], "argumentHint": v["argument-hint"]} for n, v in sorted(load().items())]


def parse(text):
    """'/name args' -> (skill dict, name, args) when /name is in the registry, else None."""
    m = re.match(r"^/([A-Za-z0-9_-]+)(?:\s+(.*))?$", text.strip(), re.S)
    if not m:
        return None
    sk = load().get(m.group(1))
    return (sk, m.group(1), (m.group(2) or "").strip()) if sk else None


def expand(skill, args):
    return skill["body"].replace("$ARGUMENTS", args).strip()


def default_panel():
    """Every lab the owner can use now: its default model (a bare 'lab:' means the CLI's own default)."""
    ab, out = P.prefs(), []
    chosen = ab.get("counselModels")
    if isinstance(chosen, list) and chosen:
        return [str(x) for x in chosen]
    for lab, st in P.status().items():
        if (st.get("account") or {}).get("signedIn") or (st.get("key") or {}).get("saved"):
            out.append(lab + ":" + ("opus" if lab == "claude" else ""))
    return out or ["claude:opus"]


def ask_one(model_id, prompt, system=""):
    """A sub-turn on any lab -> (text, error kind or ''). Never raises."""
    lab, model = P.split_model(model_id)
    try:
        order = P.credentials(lab)
        last = None
        for cred in order:                       # account first or key first, the other as the fallback
            try:
                return P.make(lab, cred).ask_once(prompt, model, system), ""
            except P.ProviderError as e:
                last = e
                if e.kind not in ("signedOut", "authExpired", "credits", "rateLimited", "badKey"):
                    break
        return "", last.kind if last else "other"
    except P.ProviderError as e:
        return "", e.kind


def run_panel(question, models, sink, ask=ask_one):
    """Ask every model the same question in parallel, one timeline row each. -> [(model_id, text, err)]."""
    rows = {}
    for mid in models:
        lab, model = P.split_model(mid)
        sink.tool("panel-" + mid, f"Asking {P.lab_name(lab)}" + (f" · {model}" if model else ""), question[:600], "panel")
        rows[mid] = None

    def one(mid):
        txt, err = ask(mid, question, "Answer the question directly and concisely. You are one of several models being asked; give your own best answer.")
        sink.tool_done("panel-" + mid, (txt or P.sentence(err, P.split_model(mid)[0]) or "No answer")[:800], bool(err))
        return mid, txt, err

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, len(models))) as ex:
        return list(ex.map(one, models))


def label(mid):
    lab, model = P.split_model(mid)
    return P.lab_name(lab) + (f" ({model})" if model else "")


def synthesis_prompt(question, results):
    parts = [f"### {label(m)}\n{t}" if t else f"### {label(m)}\n(no answer: {e})" for m, t, e in results]
    return ("Several AI models were asked the same question. Their answers follow. Write ONE answer for the owner: "
            "combine what they agree on, point out real disagreements and say which side you find stronger and why, "
            "and drop anything doubtful. Do not just list the answers.\n\n"
            f"Question: {question}\n\n" + "\n\n".join(parts))


def versus_reply(results):
    return "\n\n".join(f"## {label(m)}\n\n{t or '_No answer: ' + P.sentence(e, P.split_model(m)[0]) + '_'}" for m, t, e in results)
