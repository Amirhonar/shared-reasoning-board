# Supervision Runtime

## Purpose

The supervision runtime converts visible thinking into an interruptible control signal. It detects concrete scope conflicts early, records evidence, requests the relevant reviewer when configured, and blocks supported Codex, Claude, or Antigravity actions until a human resolves the alert.

It does not read hidden reasoning, grant approvals, change accepted decisions, or let an agent dismiss its own alert.

## Flow

```text
visible thinking arrives
        |
        v
active task/session policies are evaluated
        |
        +-- no conflict --> continue
        |
        +-- conflict --> supervision alert + optional peer review request
                              |
                              +-- observe/warn --> continue with evidence
                              |
                              +-- block --> runtime PreToolUse denies next supported action
                              |
                              +-- Codex reviewer --> public verdict is attached to later denials
```

## Policy Fields

- `mode`: `observe`, `warn`, or `block`.
- `target_agent`: optional Codex, Claude Code, or Antigravity restriction.
- `session_id`: optional single-session restriction.
- `allowed_resources`: files the task may inspect or change.
- `denied_resources`: files or directories that must not be touched.
- `prohibited_patterns`: literal text or `re:` regular expressions that signal a conflict.
- `reviewer_agent`: optional agent named in a `peer_review_requested` event.

Project control files `AGENTS.md`, `CLAUDE.md`, and `GEMINI.md` are treated as required context rather than scope drift.

## Create A Policy

```powershell
python board.py supervision policy create `
  --task TASK_ID `
  --name "Documentation-only review" `
  --mode block `
  --agent claude_code `
  --allow-resource README.md `
  --allow-resource docs/PRODUCTION_RUNTIME.md `
  --reviewer codex
```

Use `--session SESSION_ID` when a narrow task should not constrain every session for that agent.

## Review Alerts

```powershell
python board.py supervision alerts --task TASK_ID --status open
python board.py supervision resolve ALERT_ID --status acknowledged --resolution "Reviewing the conflict"
python board.py supervision resolve ALERT_ID --status resolved --resolution "Agent returned to the approved scope"
python board.py supervision resolve ALERT_ID --status dismissed --resolution "False positive; policy will be refined"
```

The live dashboard exposes the same policy and alert controls under **Supervision**.

## Agent Authority

Agents receive active policies and open alerts through `get_task_context` and `get_supervision_status`. They may call `respond_to_supervision_alert` to explain or propose a correction. No MCP tool can resolve, dismiss, or weaken a policy.

## Enforcement Boundary

- Codex and Claude Code: open blocking alerts deny subsequent supported tool calls except board operations needed to inspect and respond to the alert.
- Antigravity: the workspace hook synchronously tails the documented `transcriptPath` before each tool call, then returns native `decision: deny` when a matching blocking alert exists or the proposed action creates one.
- Hard no-bypass enforcement still requires an external OS sandbox.

## Replay Result

The recorded Antigravity documentation task was replayed with only `README.md` and `docs/PRODUCTION_RUNTIME.md` allowed. The refined detector produced five blocking alerts for genuine expansion into:

- `board.py`
- Antigravity MCP configuration files
- `cli.py`, `watchers.py`, and transcript implementation files
- `.claude/settings.json` and generated artifact files
- `runtime_adapter.py`

Required project instructions, the workspace directory, and references to the two allowed documents produced no active alerts after parser refinement.

## Automatic Reviewer

The board can automatically launch an isolated, non-interactive Codex reviewer for new `peer_review_requested` events. It sends only a bounded public evidence packet: the task charter, active policy, alert, triggering visible event, and recent public decisions or verification. It does not send private chain-of-thought or let the reviewer inspect the project workspace.

Dispatch is disabled by default. Enabling it stamps `enabled_since`, so historical requests are not consumed unless `--include-existing` is explicitly used. Hourly limits, cooldowns, and timeouts are configured in `policy/reviewer_dispatch.v1.json`.

```powershell
python board.py reviewer status
python board.py reviewer enable --max-per-hour 2 --cooldown-seconds 30
python board.py reviewer run-once
python board.py reviewer disable
```

A completed verdict is durable and appears on the dashboard and in later hook denial messages. It can recommend `aligned`, `revise`, or `human_decision_required`, but it cannot approve an action, resolve an alert, change a policy, or recursively request another review.
