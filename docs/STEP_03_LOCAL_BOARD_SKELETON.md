# Step 03: Local Board Skeleton

## Objective

Implement the first working local board skeleton for the Codex-first vertical slice.

This step creates a plain Python + SQLite CLI. It does not yet implement the full Codex adapter or tool gatekeeper. It gives us the durable event store that those pieces will use.

## Implemented Commands

```text
python board.py init
python board.py task create --title "..."
python board.py task list
python board.py task show TASK_ID
python board.py event post --type intent_to_act --agent codex --task TASK_ID --summary "..." --payload "{...}"
python board.py events --task TASK_ID
python board.py approvals list
python board.py approvals approve APPROVAL_ID --reason "..."
python board.py approvals reject APPROVAL_ID --reason "..."
```

## Implemented Tables

```text
meta
agents
tasks
events
approvals
artifacts
```

## Important Behavior

When an `intent_to_act` event has this payload field:

```json
{"requires_approval": true}
```

The board automatically creates a pending approval record.

## Example

```powershell
python board.py init
python board.py task create --title "Codex first controlled command"
python board.py event post --type intent_to_act --agent codex --task task_... --summary "Run a bounded test command" --payload '{"action_type":"shell_command","command":"npm test","requires_approval":true}'
python board.py approvals list --status pending
```

## What This Step Does Not Do Yet

- It does not intercept Codex tool calls.
- It does not block shell commands.
- It does not create file locks.
- It does not parse Codex transcripts or OTel logs.
- It does not expose MCP tools.

Those belong to the next steps.

## Next Step

Step 04 should define and implement the first gatekeeper rule:

```text
A shell command is allowed only when there is an approved intent_to_act for that exact command.
```
