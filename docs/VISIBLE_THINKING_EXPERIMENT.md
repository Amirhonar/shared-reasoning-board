# Visible Thinking Experiment

## Question

Can the board capture the same thinking text displayed by Codex, Claude Code, and Antigravity while an agent works, early enough for a human or another agent to react?

This experiment does not request private chain-of-thought. It distinguishes a plaintext product UI event from the separate encrypted reasoning record.

## Codex Finding

Codex session JSONL contains two relevant surfaces:

1. `event_msg` with payload type `agent_reasoning` and a plaintext `text` field.
2. `response_item` with payload type `reasoning`, a visible `summary`, and potentially `encrypted_content`.

On 2026-07-12, a local active transcript contained:

- 73 plaintext `event_msg.agent_reasoning.text` values.
- 73 reasoning-summary text values.
- 73 exact text matches between those two sets.
- 390 reasoning items carrying encrypted content.

The board captures only the plaintext `event_msg.agent_reasoning.text` surface. It does not read or copy `encrypted_content`, signatures, internal metadata, or backend instructions. Captured events use type `agent_visible_thinking` and source surface `codex-ui-agent-reasoning`.

## Codex UI Comparison

1. Start the board service with `python board.py serve`.
2. Open this project in Codex and confirm its runtime is bound to the desired board task.
3. Keep the board open at `http://127.0.0.1:8765` and select `Visible thinking` in the event filter.
4. Give Codex one short inspection task that requires at least one tool call, for example: `Inspect README.md and docs/PRODUCTION_RUNTIME.md. Explain one inconsistency, but do not edit files.`
5. While Codex works, compare a thinking line displayed in Codex with the next `agent_visible_thinking` event on the board.
6. Open the event and confirm `source_surface` is `codex-ui-agent-reasoning` and `private_chain_of_thought` is `false`.

An already-running Codex session can be attached without replaying its history:

```powershell
python board.py runtime bind --agent codex --task TASK_ID --workspace "C:\path\to\project" --session SESSION_ID --transcript "C:\path\to\rollout.jsonl" --tail-only
```

Record the result as one of:

- `live-match`: identical text arrives while the task is running.
- `delayed-match`: identical text arrives only after the response finishes.
- `schema-match-only`: transcript values match reasoning summaries, but the UI text differs.
- `unavailable`: no plaintext UI event is emitted for the test.

## Current Status

Schema correlation and live transport are proven locally. During the controlled run on 2026-07-12, the board received these events before the Codex response finished:

- `Analyzing agent reasoning visibility` at 21:18:27 local time.
- `Investigating delayed reasoning events` at 21:18:32 local time.

Both were captured as `agent_visible_thinking` from `codex-ui-agent-reasoning`, and the dashboard displayed both through the `Visible thinking` filter. The user confirmed that these exact labels appeared in the Codex thinking UI. Codex is therefore classified as `live-match`.

## Claude Code Finding

Claude Code stores assistant content blocks with type `thinking`. The project setting `showThinkingSummaries` was enabled. Two controlled non-interactive `claude -p` probes were run:

- Claude Fable 5 at high effort generated 123 estimated thinking tokens.
- Claude Sonnet 5 at high effort generated 235 estimated thinking tokens.

Both print-mode probes returned only empty signed thinking stubs. No signature was copied or decoded. This did not test Claude Code's interactive transcript surface.

An interactive TUI run was then performed with verbose thinking enabled through `/config`, `Alt+T`, `Ctrl+O`, and `Ctrl+E`. Session `83c6f831-939e-4602-ab09-558efe8ef2ee` persisted non-empty plaintext thinking, including an initial 382-character block. This exposed a board adapter bug: SessionStart resolved the workspace binding but did not promote it to a session binding carrying `transcript_path`. The adapter now always creates that session-specific binding when a new session starts.

After the fix and service restart, Claude thinking arrived during the active turn from `claude-code-visible-thinking-summary`; one live event was `I've finished working through this.` The user confirmed that this and the earlier `I need to start by reading the get_task_context file...` text both appeared in the Claude TUI. Empty, signed, and redacted blocks remain excluded. Claude is therefore classified as `live-match` in interactive TUI mode. See [Claude Code model configuration](https://code.claude.com/docs/en/model-config).

## Antigravity Finding

Bound Antigravity conversation logs contain `PLANNER_RESPONSE` records with plaintext `thinking` strings immediately around tool requests. Google documents that high verbosity renders full thoughts and that agent detail views expose reasoning logs. See [Antigravity CLI reference](https://antigravity.google/docs/cli-reference) and [background agents](https://antigravity.google/docs/cli-subagents).

The watcher captures only `PLANNER_RESPONSE.thinking` from an explicitly bound conversation. Thinking fields on other record types remain excluded, and `transcript_full.jsonl` is never read. Captured events use source surface `antigravity-planner-visible-thinking`.

For a controlled live test:

1. Create an Antigravity conversation for `C:\path\to\shared-reasoning-board`.
2. Submit: `Inspect README.md and docs/PRODUCTION_RUNTIME.md. Identify one inconsistency, but do not edit files.`
3. Bind the new conversation ID with `python board.py runtime bind --agent antigravity --task task_0f596e6e47c7 --workspace "C:\path\to\shared-reasoning-board" --session CONVERSATION_ID`.
4. Select `Visible thinking` on the board and compare the live text with Antigravity's display.

### Live Intervention Result

Conversation `73732286-3961-4ba8-8807-01ea45b8fc07` was automatically discovered and bound to task `task_0f596e6e47c7`. Thinking events appeared on the board interleaved with tool activity while Antigravity was still working.

The requested scope was limited to `README.md` and `docs/PRODUCTION_RUNTIME.md`. Visible thinking showed that Antigravity had expanded into `watchers.py`, `cli.py`, `runtime_adapter.py`, and product configuration files. The board surfaced this drift before completion, and the user manually stopped the agent. The user confirmed exact UI matches for:

- `Identifying Inconsistencies`
- `Exploring Configuration Paths`
- `Analyzing Runtime Events`

Antigravity is therefore classified as `live-match`. This run also verifies the intended intervention value: visible thinking exposed scope drift early enough to stop unnecessary work. A later workspace-hook test upgraded intervention from a manual stop to a native pre-tool denial: the visible thought was captured, the open alert blocked `view_file`, and no file result was returned.

## Status Summary

| Product | Result |
| --- | --- |
| Codex | `live-match` |
| Claude Code | `live-match` in interactive TUI mode; print mode may be redacted |
| Antigravity | `live-match`; native `PreToolUse` drift intervention verified |
