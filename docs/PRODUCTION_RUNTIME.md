# Production Runtime

## Completion Target

The implemented target is the technically achievable form of shared reasoning:

> Capture every supported visible output and action automatically, require explicit public intent for controlled actions, coordinate agents through shared tasks and resource claims, preserve evidence, and report unavailable internal reasoning honestly.

Private chain-of-thought, hidden prompts, model activations, encrypted reasoning, and vendor backend state remain out of scope.

## Architecture

```text
Codex hooks + transcript ---------+
                                  |
Claude hooks + MessageDisplay ----+--> SQLite board --> HTTP API --> live dashboard
                                  |         ^              |
Antigravity hook + MCP + watcher -+         |              +--> human approvals
                                            |
All three MCP clients ----------------------+--> plans, decisions, locks, verification
```

The service is implemented with the Python standard library and binds to `127.0.0.1` by default.

## Runtime Capture

### Codex

Project configuration: `.codex/config.toml`

Automatic events:

- session start
- user prompt submission
- supported pre-tool and post-tool calls
- subagent lifecycle
- stop lifecycle
- visible `agent_message` transcript events
- plaintext `event_msg.agent_reasoning` visible thinking summaries

Excluded:

- `response_item` records with type `reasoning`, including `encrypted_content`
- encrypted content, signatures, backend instructions, and secret-shaped fields

Codex documents `PreToolUse` as a guardrail with incomplete interception for some `unified_exec` and non-hook tool paths. The board reports that limitation instead of calling it hard enforcement.

### Claude Code

Project configuration: `.claude/settings.json` and `.mcp.json`

Automatic events:

- session start and end
- user prompt submission
- `MessageDisplay` visible assistant text
- pre-tool, post-tool, and failed-tool calls
- subagent lifecycle
- visible assistant transcript text
- non-empty plaintext thinking summaries when `showThinkingSummaries` is enabled

Excluded:

- empty/signed thinking stubs and blocks of type `redacted_thinking`
- thinking signatures and redacted payloads
- secret-shaped fields and credentials

`PreToolUse` denies supported shell, file-edit, and write-shaped MCP calls until an exact board approval exists. Project hooks can still be disabled by starting Claude without project customizations, so this is not an OS boundary.

### Antigravity

Central MCP configuration: `~/.gemini/config/mcp_config.json`

Workspace hook configuration: `.agents/hooks.json`

Automatic read-only watcher sources:

- `task.md`
- `implementation_plan.md`
- `walkthrough.md`
- `codebase_analysis.md`
- visible `PLANNER_RESPONSE.content`
- tool call and result metadata
- screenshots and other artifacts referenced by copied plans

The watcher reads `~/.gemini/antigravity/brain/<conversation-id>` and copies curated artifacts into the board artifact store. It never reads `transcript_full.jsonl`. For an explicitly bound conversation, it captures plaintext `PLANNER_RESPONSE.thinking` displayed by Antigravity's high-verbosity surface and excludes thinking fields on other record types.

The documented `PreToolUse` hook receives `toolCall`, `conversationId`, `workspacePaths`, and `transcriptPath`. The board synchronously ingests new visible planner thinking, attaches the conversation to the workspace task, evaluates supervision and action policies, and returns Antigravity's native `allow` or hard `deny` decision. Install it with:

```powershell
python board.py runtime install-antigravity-hook --workspace "C:\path\to\project"
```

This remains a workspace customization boundary. It can be disabled or bypassed by running Antigravity outside that configured workspace, so it is not an OS sandbox.

## Action Lifecycle

1. A runtime is bound to a task by workspace or session.
2. The agent reads task context and publishes a public plan through MCP.
3. Before a supported write or execution, the hook derives a canonical action key.
4. Related files receive renewable write claims.
5. An `intent_to_act` event and pending human approval are created automatically.
6. The tool call is denied until the exact action is approved.
7. Retrying the same action after approval records `tool_call_started`.
8. The post-tool hook records output, failure state, and related resources.
9. Agents or humans publish verification against the resulting evidence.

Approval-granting tools are deliberately absent from MCP.

Visible-thinking supervision adds task/session policies, open alerts, reviewer requests, and human-only resolution. A quota-controlled worker can send new requests to an isolated Codex reviewer using only bounded public evidence. The verdict becomes shared feedback, while supported Codex, Claude, and Antigravity hooks continue to deny subsequent actions until a human resolves the alert.

## Capability Matrix

| Capability | Codex | Claude Code | Antigravity |
|---|---|---|---|
| Shared MCP context | Configured | Configured, awaiting first project trust | Configured, refresh required |
| Automatic visible output | Transcript `agent_message` | `MessageDisplay` and transcript text | Visible planner content and artifacts |
| Automatic visible thinking | Confirmed `agent_reasoning` UI summaries | Confirmed interactive TUI plaintext summaries; print mode can return empty signed stubs | Confirmed `PLANNER_RESPONSE.thinking` for bound conversations |
| Automatic tool evidence | Supported hook events | Supported hook events | Pre-tool hook plus transcript/tool watcher |
| Pre-action intent | Automatic for supported hooks | Automatic for supported hooks | Automatic for supported `PreToolUse` calls |
| Human approval blocking | Hook-level | Hook-level | Hook-level native hard deny |
| File claims/conflicts | Yes | Yes | Yes for hook-intercepted file actions |
| Independent reviewer dispatch | Automatic bounded backend | Can request/respond; no automatic backend yet | Can request/respond; no automatic backend yet |
| Hidden reasoning | Excluded | Excluded | Excluded |
| Hard no-bypass enforcement | No | No | No |

Hard no-bypass enforcement requires launching every agent inside a controlled sandbox or OS policy where direct file and process access is unavailable except through the board. That is a separate deployment mode, not something an MCP server can guarantee.

## Verification Performed

- Python compilation for all entry points and modules.
- TOML and JSON validation for Codex, Claude, and Antigravity configurations.
- Codex CLI confirmed hooks enabled and all board MCP tools loaded.
- Claude Code doctor reported a healthy `2.1.207` installation and detected the project MCP server.
- Local hook contract tests captured a Claude visible message and automatically denied a Codex shell action pending human approval.
- Fourteen automated integration tests cover approvals, action evidence, runtime binding, lock conflicts, visible-thinking filtering, supervision drift/noise behavior, native Antigravity hook blocking and launcher installation, Antigravity artifacts, reviewer dispatch/feedback and usage filtering, and the MCP authority boundary.
- Live Codex, Claude interactive TUI, and Antigravity comparisons confirmed exact visible-thinking matches.
- Claude interactive testing exposed and fixed a missing session transcript binding; print mode remains a distinct, potentially redacted surface.
- The original Antigravity live test detected scope drift and led to a manual stop. The corrected desktop hook was then live-tested: Antigravity loaded `.agents/hooks.json`, invoked the workspace launcher, the board recorded `action_blocked_supervision`, and the transcript contained an `ERROR_MESSAGE` with the matching alert instead of a `VIEW_FILE` result.
- Desktop and mobile browser verification covered every dashboard view with no horizontal overflow, clipped control text, or console errors.

## Main Files

```text
board.py                              main CLI
board_service.py                      live service entry point
board_hook.py                         Codex, Claude, and Antigravity lifecycle hook
board_watch.py                        standalone watcher
board_mcp.py                          multi-agent MCP server
src/shared_reasoning_board/storage.py schema and persistence
src/shared_reasoning_board/service.py HTTP API and service
src/shared_reasoning_board/runtime_adapter.py hook and transcript processing
src/shared_reasoning_board/review_dispatcher.py quota-controlled Codex reviewer worker
src/shared_reasoning_board/watchers.py Antigravity and transcript watcher
web/                                  live dashboard
tests/                                integration tests
```
