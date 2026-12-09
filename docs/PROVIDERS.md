# Providers: one chat, many AI labs

Design notes for running the island chat on more than Claude. Research source: **T3 Code**
(<https://github.com/pingdotgg/t3code>, shallow clone read at the time of writing, `/tmp/t3code`). T3 Code is
**MIT licensed** (Copyright (c) 2026 T3 Tools Inc.). Nothing was copied: we read how it works and wrote our own
small Python version. If code is ever lifted from it, keep its copyright notice and the MIT text.

## 1. What T3 Code does (file references are paths in its repo)

| Topic | How T3 does it | Where |
|---|---|---|
| Provider contract | One `ProviderAdapterV2` interface; every provider emits the same event stream (`provider_session / provider_turn / node / message / turn_item / steer / command_output ...`) | `packages/provider-core/src/server/ProviderAdapter.ts` |
| Claude | **Claude Agent SDK** query runner, not `claude -p`; skills dispatched as `/name` at the start of the text block | `apps/server/src/orchestration-v2/Adapters/ClaudeAdapterV2.ts`, `apps/server/src/provider/Drivers/ClaudeSkillDispatch.ts` |
| Codex | Spawns `codex app-server` and speaks its JSON-RPC (no `jsonrpc` field). Methods: `initialize`, `thread/start`, `thread/resume`, `turn/start`, `turn/interrupt`, `account/read`, `model/list`; notifications `item/started`, `item/completed`, `item/agentMessage/delta`, `item/reasoning/*Delta`, `turn/completed`, `error`; server requests `item/commandExecution/requestApproval`, `item/fileChange/requestApproval`, `item/tool/requestUserInput`. Approval answers: `accept / acceptForSession / decline / cancel`. Errors carry `codexErrorInfo` (`unauthorized`, `usageLimitExceeded`, `httpConnectionFailed`, ...) | `packages/effect-codex-app-server/src/{client,protocol}.ts`, `_generated/schema.gen.ts`, `apps/server/src/orchestration-v2/Adapters/CodexAdapterV2.ts`, `apps/server/src/provider/CodexProvider.ts` (account/model probes) |
| Everything else (Grok Build, Gemini, Copilot, OpenCode, Pi, Kimi, Droid...) | **ACP** (Agent Client Protocol) over the agent's stdio. A generic runtime + a registry of per-agent quirks | `packages/provider-acp/src/server/AcpSessionRuntime.ts`, `packages/provider-acp-registry/src/server/*Acp.ts`, `docs/user/providers-acp.md` |
| ACP lifecycle | spawn -> `initialize` (client capabilities, `protocolVersion`) -> `authenticate(methodId)` when the agent requires it (also retried on an auth-required error) -> `session/new` or `session/load` / `session/resume` (when advertised) -> `session/prompt` -> streamed `session/update` (`agent_message_chunk`, `agent_thought_chunk`, `tool_call`, `tool_call_update`, `plan`, `available_commands_update`) -> `session/cancel`; model via `session/set_config_option` or `session/set_mode` | `AcpSessionRuntime.ts` (initialize ~L2347, session/new ~L2523, cancel ~L2690, set_mode ~L3019) |
| Tool approval | ACP `session/request_permission` is answered per the thread's *permission mode*: supervised (ask), auto-accept edits, auto, full access. File reads and searches never wait. Paths are checked canonically (symlink-aware) before an edit is auto-approved | `packages/provider-acp/src/server/clientPolicy.ts`, `docs/user/permission-modes.md` |
| MCP tools | Handed to every agent as `mcpServers` on session create/load/resume (stdio, or HTTP over a bridge for agents that reject stdio, e.g. Copilot 1.0.105) | `mcpOverAcpBridge.ts`, `apps/server/src/mcp/AcpMcpStdioBridge.ts`, `provider-acp-registry/src/server/mcpTransport.ts` |
| Auth detection / login | Each CLI owns its login. T3 asks the agent (ACP `authMethods`, Codex `account/read`), shows browser or terminal sign-in, and stores nothing itself; API keys are env vars on the provider instance | `provider-acp-registry/src/server/auth.ts`, `authenticationState.ts`, `ClaudeAuth.ts`, `CodexCliAuth.ts` |
| Model listing | The agent reports its models/options (ACP config options); Codex `model/list`; Claude from a manifest + probe; custom model ids can be added by hand | `CodexProvider.ts` (~L527), `ClaudeModelCatalog.ts`, `learnedModelOptions.ts` |
| Error mapping | A failure has a class (`usage_limit, provider_error, transport_error, permission_error, validation_error, unknown`), message, code, retryable, resetAt | `packages/contracts/src/orchestrationV2.ts` (`OrchestrationV2ProviderFailure`) |
| Switching provider mid-thread | `selectionTransition`: apply on next turn, restart the session, or create a new provider session **with a handoff** of the conversation so far | `packages/provider-core/src/server/selectionTransition.ts` |
| Skills / multi-agent | Skills are per-provider files (`~/.claude/skills`, Antigravity skills); mentions are rewritten per provider. Subagents are native to Claude/Codex/Copilot and shown as child rows; "side chat" panes; workflows (`~/.t3/workflows/*.ts`) can launch several agents. **No built-in "ask several models then synthesise" skill.** | `Drivers/ClaudeSkills.ts`, `AntigravitySkills.ts`, `skills/t3-workflows/SKILL.md`, `apps/web/src/lib/sideChatPane.ts` |

What we took from it: ACP as the generic path, Codex as its own app-server adapter, per-lab auth owned by the CLI,
`authenticate` + `session/load` handling, approvals decided by policy (reads never wait), MCP for tools, errors
as classes, and a **handoff when the lab changes**.
What we did not take: Effect/TypeScript runtime, its event store, per-agent registry quirks (add them in
`~/.config/panacea-ai/providers.json` if a CLI needs more than argv/env), checkpoints/rollback, terminals.

## 2. Our design

```
island chat ──POST /v1/chat/completions (model = "opus" | "openai:gpt-5" | "gemini:gemini-2.5-pro" ...)──▶ bridge.py
                          run_chat(): split model id → skill registry → route
                                          │
        claude (bare id or claude:x) ─────┼───▶ ask_claude()  [unchanged: claude -p stream-json, approve-mcp, auto mode]
        openai  ──▶ CodexProvider  ───────┤        codex app-server (JSON-RPC lite)
        gemini / copilot / grok / any ────┤──▶ AcpProvider    <cli> <acp flag>  (JSON-RPC 2.0, ACP v1)
                                          ▼
                       Sink (LiveSink): text / think / tool rows / plan / approval cards  →  live.json, approval.json
```

Files (bridge repo): `bridge.py` (routing, LiveSink, per-lab state), `providers.py` (adapters + credentials + error
classes + policy), `skills.py` (registry + co-op), `notebook-mcp.py` (the notebook as an MCP server),
`approve-mcp.py` (now importable; takes the lab identity), `tests/` (mocks + end-to-end test).

**Model ids.** `cfg.aiModel` is `opus|sonnet|haiku` (Claude, exactly as before), `claude:opus`, or `lab:model`
(`openai:gpt-5`, `gemini:gemini-2.5-pro`, `grok:grok-4`, `copilot:`...; an empty model = the CLI's own default). Settings > AI's
"Model for new chats" and the chat's model menu both write this.

**Provider interface** (`providers.py`):

* `run_turn(prompt, model, session, sink, mcp) -> (reply, session_id)`: streams into the sink; raises `ProviderError(kind, lab)`.
* `ask_once(prompt, model, system) -> text`: a **sub-turn**: fresh session, no tools, every approval denied, nothing written to the
  chat or to anyone's history. Implemented for ACP, Codex and Claude (`claude -p --tools "" --no-session-persistence`). This is what
  co-op skills run on other labs.
* `cancel()`: ACP `session/cancel` / Codex `turn/interrupt`; the stop button also kills the process after 4 s.
* Claude's streaming path stays in `ask_claude`; `ClaudeSub` only adds `ask_once`.

**Session continuity.** Claude: the existing single session (`state.json`). Other labs: `labs.json` keeps one session id per lab;
the lab is resumed with `session/load` (ACP, when the agent advertises it) or `thread/resume` (Codex). One process per turn, so
nothing idles. When a lab has no session, or **another lab answered last**, the turn starts with the system brief, the notebook and
the end of the shared journal (the handoff, like T3's `create_with_handoff`). The journal logs every exchange under the lab's name.

**Credentials.** Each CLI owns its sign-in (Settings > AI runs it). `panacea-ai status` says what is installed/signed in/keyed.
`prefs.useFirst` (the Settings page writes `first`; both are read) orders `account`/`key`; a lab is tried in that order and the other
is the fallback on signedOut / credits / badKey. The key is read from the GNOME keyring by the bridge and given to the child
**only as env** (`keyenv` in `LABS`), and only when the key is the credential in use. ACP `authenticate` picks the api-key method in key mode
and the other method in account mode. Claude: unchanged unless `useFirst=key` and a keyring key exists (then `ANTHROPIC_API_KEY` is set
for that run), plus one retry with the key when the account is signed out / over its limit and a key exists.

**Abilities** (`prefs.json` + the island's `claudeBrowser`): `web` -> claudezilla MCP is handed in; `notebook` -> `notebook-mcp.py` is
handed in (and the notebook is in the brief); `pc` -> without it every execute/edit/delete request is refused; `askFirst` (`pcAsk`) ->
those requests show the approval card, else they run. Always: reads/searches never wait; read-only shell commands (`approve-mcp.auto_ok`)
run without a card; the destructive list (`ASK` in `bridge.py`) always asks; browser tools follow `claudeBrowserAsk` (`actions|all|none`).
Claude's own rules (auto mode, its `ask` list) are untouched.

**Events to the island** (all existing formats, plus fields): `live.json` has `lab, labName, model` for the whole run; steps are the
same `text/think/tool/card` rows; the plan becomes `todos`; `approval.json` carries `lab, labName, model` and its `tuid` is the tool
call, so the card sits where the step is; the notification reads "<Lab> wants to: ..." with app name "Panacea <Lab>"; `live.last` and the
HTTP reply (`panacea` object) carry `lab, labName, model, switched {from,to}, err {kind,lab,labName,detail}`.

**Errors.** `signedOut | badKey | credits | offline | notInstalled | rateLimited | modelUnavailable | contextTooLong | crashed | timeout | authExpired | other`
(`providers.KINDS`; see section 7), from: spawn failure, ACP error code `-32000` and messages, Codex `codexErrorInfo`, HTTP status + text. The reply text becomes one plain sentence (`providers.sentence`) and the island builds the
AiErrCard from `err` (lab logo, "Gemini can't be reached"...). Claude errors the bridge recognised get the same treatment; unknown ones
keep `Claude bridge error: ...`.

**Island side** (`chat-patch.py` v80, `settings/PsAi.qml`): the model menu = Claude's three + every connected lab's models; `finish()` keeps
lab/model/switched on the message; each AI message shows its lab's static greyed logo and name, or "Switched to X"; the thinking line and the
approval card use `PkLabMark` (animated) for non-Claude labs and say "<Lab> is thinking" / "<Lab> wants to ..."; the error card names the lab.

## 3. Skills (one registry, every model) and co-op skills

`~/.config/panacea-ai/skills/NAME.md` (frontmatter `description`, `argument-hint`, `mode`, `models`; body = the prompt, `$ARGUMENTS`) plus
built-ins in `skills.py`. The bridge parses `/name args` **before** routing:

* `mode: prompt` (`/tldr`, `/eli5`, your own): the body becomes the message and runs on whatever model is selected. The "translation per provider"
  is just that: a skill is a prompt, and tools/MCP are the same for every lab, so nothing is Claude-only. (T3 instead rewrites per-provider skill
  files; we have one source of truth.)
* Claude Code's own commands (`/compact`, `/context`, `/usage`...) are not in the registry and pass through to Claude untouched. A registry
  file with the same name as one of them overrides it.
* The `/` picker (`commands.json`) lists Claude's commands plus the registry's.

Co-op skills run **sub-turns on other labs** (`ask_once`, in parallel), each as a timeline row ("Asking Gemini · ..."), then:

| Skill | What happens |
|---|---|
| `/counsel <q>` | The panel answers; the **selected model** gets all answers and writes one synthesis (agreements, real disagreements, which side is stronger). Because the synthesis is a normal turn, it keeps tools, approvals and session continuity. |
| `/versus <q>` | The panel answers; the reply is the answers side by side (`## Gemini (model)` ...), no synthesis. |
| `/second-opinion <q>` | The selected model answers; one other lab then checks the answer; both appear in the reply. |

The panel is `models:` in the skill, else `prefs.counselModels` (list of `lab:model`), else every lab that is signed in or keyed (its default
model; Claude = opus). New co-op shapes are new `mode`s in `skills.run_panel` callers (`run_chat`): the building block is
`skills.ask_one(model_id, prompt)` which handles credentials, fallbacks and never raises.

## 4. Testing

`python3 tests/run_tests.py` starts the bridge in a throwaway `HOME` against `tests/mock_acp_agent.py` and `tests/mock_codex_app_server.py`
(fake `panacea-ai`, `secret-tool`, `notify-send`; the real chat, keyring and Claude are never touched). 32 checks: streaming, per-lab
sessions + `session/load`, handoff on switch, switch metadata, approvals (card, lab on the card, allow, deny, destructive, PC off, ask-first off),
read-only auto-allow, key vs account env and `authenticate` method, error kinds (ACP, Codex, notInstalled), Codex flow, skills (prompt, counsel, versus,
usage), stop. Claude was tested with one real `haiku` turn through the new code in a separate sandbox HOME and port.

## 5. Owner checklist (real CLIs)

Nothing here was run for you. Per lab: install, sign in from **Settings > AI** (it runs the CLI's own login), pick a model, send "hello", then
"make an empty file /tmp/x" (should show a card with the lab's name; Deny it once), then `/counsel what is 2+2`.

| Lab | Install | Sign in | Notes |
|---|---|---|---|
| ChatGPT (Codex) | `npm install -g @openai/codex` | Settings > AI > ChatGPT (`codex login --device-auth`) | Uses `codex app-server`. Key mode passes `OPENAI_API_KEY`/`CODEX_API_KEY` (unverified that app-server honours env keys; account mode is the safe path). |
| Gemini | `npm install -g @google/gemini-cli` | Settings > AI > Gemini (opens `gemini` once) | `gemini --experimental-acp`. Flag name moves between releases: if it fails, put the right argv in `providers.json`. |
| GitHub Copilot | `npm install -g @github/copilot` | Settings > AI > Copilot (`copilot login`) | `copilot --acp` (preview). Its MCP servers are handed over on the command line (`--additional-mcp-config <json>`, `mcpFlag` in the lab spec; section 7), because session/new `mcpServers` was rejected by 1.0.105. |
| Grok | beta installer (see x.ai) | Settings > AI > Grok (`grok login`) | `grok agent stdio` (beta). |
| Any other ACP agent | its own | its own | add `{"mylab": {"name":"My lab","kind":"acp","cli":"mycli","argv":["mycli","acp"],"keyenv":["MY_KEY"]}}` to `~/.config/panacea-ai/providers.json` |

After the first install, restart the bridge once (`systemctl --user restart panacea-claude`; it was **not** restarted by this work because a chat was running).

## 6. Known gaps

* Real Codex / Gemini / Copilot / Grok CLIs were not available: their adapters are tested against mocks written from T3's schemas and the ACP spec.
  Expect small fixes (flag names, model-switch method, MCP `config` shape for Codex).
* Per-turn process spawn: ~1-2 s startup per message on other labs; no warm pool yet.
* No message injection mid-run for other labs (the chat queues it for the next turn); no usage ring (`ctx`) for them.
* ACP tool kinds are agent-reported; an agent that mislabels a write as `read` will not be asked. Edit paths are not canonicalised like T3's `clientPolicy.ts`.
* OpenRouter is a plain HTTP adapter (section 7): text + MCP tool calls, no attachments/images, history kept in a local file (about 160 kB, oldest exchanges dropped).
* Notifications: the bridge's text and app name carry the lab; the notification card's own animated mark (and the island pill's glow colour while a
  non-Claude lab works) were not changed (`PkNotifCard`/`IslandPill` read nothing from the bridge yet).
* The island UI patch (v80) is lint-clean and applies byte-identically on top of the old output, but was not exercised in the running shell.

## Tool steps and approvals are one thing for every model

- `providers.normalize_call` / `codex_call` turn an ACP or Codex tool call (kind, title, rawInput, locations, diff content) into Claude's tool
  name + input (Read, Grep, Glob, Bash, Edit, Write, WebSearch, WebFetch, firefox_*). `bridge.label_of` / `detail_of` word it, so the chat renders
  it exactly like a Claude step (results, diffs, errors via tool_done). Unknown tools: "Using <title> <most relevant input>".
- Approvals: `approve-mcp.py` holds the one policy (`approvals_mode`, `risk`, `needs_card`, the destructive list). prefs.json `approvals` =
  everything | changes (default) | risky | never, set by Settings > AI tiles. Claude: permission mode + ask list + the approve tool; ACP:
  session/request_permission answered per policy; Codex: approvalPolicy + its approval requests. Agents that never ask before reading cannot be
  made to ask ("everything" only covers what they ask).
- live.json gets lab/labName/model first thing in a turn; the island takes the lab from the model the message was sent with.

## 7. Additions (chat patch v86)

**Model names.** `bin/panacea-ai` `pretty_model()`: `gpt-5.1-codex-max` -> GPT-5.1 Codex Max, `gpt-5-mini` -> GPT-5 mini, `o4-mini` -> o4 mini,
`codex-mini-latest` -> Codex Mini, `gpt-oss-120b` -> gpt-oss 120b. Ids are untouched (routing); only `name` is made.

**OpenRouter** (`providers.OpenRouterProvider`, lab id `openrouter`, kind `openrouter`, key only). `panacea-ai key set openrouter` stores the key (keyring, service
`panacea-ai`); `panacea-ai models openrouter` lists the public `/models` filtered to current chat models; `status` shows it keyed. Chat is `POST /chat/completions`
with `stream: true` (SSE; `delta.content`, `delta.reasoning` -> the thinking line, `delta.tool_calls`). Tools: the same MCP servers the other labs get
(`mcp_for_acp()`: notebook, claudezilla) are started by a small stdio MCP client (`McpClient`: initialize, tools/list, tools/call) and offered as function tools named
`server__tool`; every call goes through the one approval policy (`policy()`), shows as a normal step/card and loops up to 14 rounds. The brief arrives as the system message;
the conversation is kept in `~/.local/state/panacea-claude/openrouter/<session>.json`. `ask_once` (co-op panels) is a tool-less single call. HTTP 401/402/404/408/429 and
the text of the error (context length ...) map to error kinds. The `url` in the lab spec can be overridden in `providers.json` (tests use a mock server).

**Copilot MCP.** Verified against Copilot CLI 1.0.123 (`copilot help mcp`): servers are `{"mcpServers": {name: {"type": "local", "command", "args", "env": {}, "tools": ["*"]}}}`;
`--additional-mcp-config <json|@file>` adds them for one session without touching `~/.copilot/mcp-config.json`, and `copilot --additional-mcp-config <json> mcp list` shows
them. A lab spec with `"mcpFlag": "<flag>"` gets its servers that way (`providers.mcp_config_json`) and an empty `mcpServers` in session/new (no duplicates). Copilot's permission
requests for those tools are answered by the same policy. Not verified live (no Copilot subscription): only that the CLI accepts the flag and lists the server.

**Error cards.** `bridge.err_meta` puts `{kind, code, lab, labName, detail}` on `live.last.err` and the HTTP reply (`panacea.err`). `providers.classify` order: context too long,
model unavailable, credits, rate limit, bad key, auth expired (token/refresh/403), signed out, offline, timeout, not installed, crashed (process ended, protocol/parse error,
"no output from claude"), other. Claude's CLI errors, a missing CLI (ENOENT) and timeouts go through the same function. The chat's `errCard()` (chat-patch.py, AiErrCard)
words each kind as the lab: "Grok is rate limited", "Gemini doesn't have that model", "This chat is too long for Claude", "Codex stopped unexpectedly", "OpenRouter took too long",
"Copilot needs you to sign in again". Fix buttons: sign in again, try again (puts the last message back), pick a model (opens the model menu), open AI settings.

**CONTEXT.md.** `~/.config/panacea-ai/CONTEXT.md` (default shipped as `assets/CONTEXT.md`; install.sh copies it only if missing and always refreshes
`~/.local/lib/panacea-claude/CONTEXT.default.md` as the fallback) replaces the old `SYSTEM` string. Claude gets `context() + browser note + notebook + profile` in
`--append-system-prompt`; other labs get the same `context()` inside `<instructions>` (new session or lab switch). `context()` strips `<!-- -->` comments and adds one line:
"This turn you are <Lab> (<model>)." The notebook prompt was cut to the mechanics (path, how to edit, size) so nothing is said twice.
