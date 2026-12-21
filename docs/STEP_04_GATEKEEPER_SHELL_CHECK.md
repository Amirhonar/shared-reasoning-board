# Step 04: Gatekeeper Shell Command Check

## Objective

Add the first enforceable gatekeeper decision:

```text
A shell command is allowed only when there is an approved intent_to_act for that exact command on the same task.
```

This does not execute shell commands. It provides the decision function that a future Codex wrapper or hook can call before execution.

## New Command

```powershell
python board.py gate check-shell --task TASK_ID --command "python --version"
```

## Decision Rules

The check returns `allowed: true` only when all are true:

- The task exists.
- There is an `intent_to_act` event for the task.
- The intent payload has `action_type: shell_command`.
- The intent payload has a `command` exactly matching the requested command.
- The approval record for that intent is `approved`.

If a matching intent exists but approval is pending, the decision is `needs_human_review`.

If a matching intent exists but approval was rejected, the decision is `rejected`.

If no matching approved intent exists, the decision is `blocked`.

## Exit Codes

```text
0 = allowed
nonzero = blocked / pending / rejected / input error
```

Wrappers should parse the JSON `allowed` field rather than depend on a specific nonzero code across shells.

## Why Exact Match First

Exact matching is intentionally conservative for the first gate. Later versions can add command normalization, command categories, risk scoring, and approval leases.

## Next Step

Step 05 should add a tiny command runner wrapper:

```text
board run --task TASK_ID -- command args...
```

The wrapper should call `gate check-shell` first, run the command only if allowed, and then record `tool_call_started` and `tool_call_finished` events.

