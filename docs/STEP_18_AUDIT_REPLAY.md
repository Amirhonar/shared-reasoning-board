# Step 18: Audit Replay

## Objective

Reconstruct a task timeline from board events, approvals, artifacts, and evaluations.

## Added Command

```powershell
python board.py audit replay --task TASK_ID
python board.py audit replay --task TASK_ID --include-full-payload
```

The replay shows:

```text
event timestamp
event id
event type
agent id
source
summary
parent event id
selected payload fields
linked approvals
linked artifacts
```

## Verification

Smoke command:

```powershell
python board.py audit replay --task task_5299004065fa
```

Result:

```text
event_count: 6
intent_to_act: python --version
tool_call_started
tool_call_finished
intent_to_act: python --help
result_evaluation
policy_blocked_intent: rm -rf C:\tmp\not-real
```

