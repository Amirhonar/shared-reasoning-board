# Shared Reasoning Board

A live external reasoning, evidence, and action-coordination layer for Codex, Claude Code, and Google Antigravity.

The board does not request or expose private chain-of-thought. It automatically records supported visible output, public plans and decisions, prompts, tool activity, artifacts, approvals, locks, conflicts, and verification evidence.

## Current Implementation

- SQLite schema v4 with tasks, events, approvals, artifacts, runtime bindings, resource locks, decisions, verifications, supervision policies, supervision alerts, and durable reviewer dispatches.
- Local HTTP service and live responsive dashboard.
- Multi-agent MCP server with no approval-granting tool.
- Codex lifecycle hooks, visible output ingestion, and plaintext `agent_reasoning` UI-summary capture.
- Claude Code lifecycle hooks, `MessageDisplay` capture, interactive TUI thinking-summary ingestion, and project MCP configuration.
- Antigravity central MCP configuration, workspace `PreToolUse` gate, and visible planner-thinking, plan, walkthrough, transcript, tool, and artifact watcher.
- Automatic pre-action intent and human approval checks for supported Codex, Claude, and Antigravity shell/file/write calls.
- Cross-agent file and directory claims with renewable leases and conflict detection.
- Selective visible-thinking supervision with task/session scope allowlists, warnings, blocking alerts, peer-review requests, budgeted automatic Codex review, and human-only resolution.
- Automatic filtering of encrypted/internal reasoning, signed, secret, and credential fields. Confirmed plaintext Codex and bound Antigravity UI-thinking surfaces are captured separately; Claude summaries are captured only when its provider supplies non-empty plaintext.
- Automated integration tests.

## Setup note

The tool configuration files in this repository (`.mcp.json`, `.claude/settings.json`, `.codex/config.toml`, `.agents/`) use the placeholder path `C:\path\to\shared-reasoning-board` and a plain `python` command. Replace the placeholder with the folder where you cloned the repository before starting the agents.

Requirements: Python 3 only. The board uses the standard library; there is nothing to install. The database (`.board/board.db`) and the `artifacts/` folder are created empty on first start.

## Start

```powershell
cd "C:\path\to\shared-reasoning-board"
python board.py serve
```

Open `http://127.0.0.1:8765`.

The service is currently configured on localhost only. Do not expose it to a network without adding authentication and transport security.

## Create And Bind A Task

```powershell
python board.py task create --title "My shared task" --description "What the agents should accomplish"
python board.py runtime bind --agent codex --task TASK_ID --workspace "C:\path\to\project"
python board.py runtime bind --agent claude_code --task TASK_ID --workspace "C:\path\to\project"
python board.py runtime bind --agent antigravity --task TASK_ID --workspace "C:\path\to\project"
python board.py runtime install-antigravity-hook --workspace "C:\path\to\project"
```

For an Antigravity conversation that cannot be matched from its workspace text:

```powershell
python board.py runtime discover-antigravity
python board.py runtime bind --agent antigravity --task TASK_ID --workspace "C:\path\to\project" --session CONVERSATION_ID
```

## One-Time Product Trust

- Codex: open the trusted project and use `/hooks` to review and trust the project hook definitions if prompted.
- Claude Code: open the project and approve the `shared_reasoning_board` project MCP server when prompted.
- Antigravity: refresh installed MCP servers, then reload the workspace so `.agents/hooks.json` is active. Use `/hooks` in Antigravity CLI to inspect loaded hooks.

These trust decisions intentionally remain outside the agent toolset.

## Useful Commands

```powershell
python board.py runtime status
python board.py runtime scan
python board.py review pending
python board.py events --task TASK_ID --limit 200
python board.py lock list
python board.py supervision policy list --task TASK_ID
python board.py supervision alerts --task TASK_ID --status open
python board.py reviewer status
python board.py reviewer enable --max-per-hour 2 --cooldown-seconds 30
python -m unittest discover -s tests -v
```

## Honest Boundary

All three integrations remain project-level guardrails rather than OS-level sandboxes. Codex documents incomplete interception for some tool paths. Antigravity now uses its documented workspace `PreToolUse` hook to return native hard-deny decisions, but the hook can still be disabled or bypassed by running outside the configured workspace/customization layer.

See [Production Runtime](docs/PRODUCTION_RUNTIME.md) for architecture, capture rules, verification, and the capability matrix.

See [Visible Thinking Experiment](docs/VISIBLE_THINKING_EXPERIMENT.md) for the Codex capture evidence and UI comparison procedure.

See [Supervision Runtime](docs/SUPERVISION_RUNTIME.md) for policy modes, intervention behavior, and CLI examples.

See [Reviewer Dispatch](docs/REVIEWER_DISPATCH.md) for the Codex reviewer evidence boundary, quotas, and operations.
