# Reviewer Dispatch

## Purpose

Reviewer dispatch turns a durable `peer_review_requested` event into one independent, structured Codex verdict. It lets another agent challenge a visible intent before work continues without pretending that private model reasoning is shared.

## Evidence Boundary

The reviewer receives only:

- The task title, description, and status.
- The open supervision alert and its evidence.
- The active supervision policy.
- The triggering visible-thinking or public event, when available.
- A bounded set of recent public plans, decisions, outputs, and verifications.
- An explicit statement that approval and resolution remain human-only.

The reviewer runs in an isolated board directory with a read-only sandbox, no project rules, no user configuration, and no permission to inspect the project workspace or call tools. Its output is validated against a fixed JSON schema.

## Dispatch Controls

Configuration lives at `policy/reviewer_dispatch.v1.json` and defaults to disabled. The main controls are:

- `max_dispatches_per_hour`: upper bound on model launches.
- `cooldown_seconds`: minimum delay between launches.
- `timeout_seconds`: hard subprocess timeout.
- `max_prompt_chars`: evidence packet size bound.
- `dispatch_existing_requests`: false by default to avoid consuming an old backlog.
- `auto_resolve_alerts`: permanently false in the current authority model.

```powershell
python board.py reviewer status
python board.py reviewer enable --max-per-hour 2 --cooldown-seconds 30
python board.py reviewer run-once
python board.py reviewer run-once --force --include-existing
python board.py reviewer disable
```

## Durable States

Each request is atomically claimed once and stored in `review_dispatches` as `running`, `completed`, or `failed`. A completed record contains the structured verdict and reported token usage. The dashboard shows it beside the alert, and supported runtime hooks include its summary and correction in later denial messages.

Failures do not fail open: the alert remains unresolved and the next denial states that human review is required. The current version does not retry a failed dispatch automatically.

## Authority Boundary

The reviewer may return `aligned`, `revise`, or `human_decision_required`. It cannot grant tool approval, resolve or dismiss an alert, weaken a policy, edit project files, or create a recursive review. Only the human-facing CLI or dashboard can change alert status.
