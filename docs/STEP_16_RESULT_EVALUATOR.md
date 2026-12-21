# Step 16: Result Evaluator

## Objective

Make result checks first-class board events instead of only implicit review fields.

## Added Command

```powershell
python board.py review evaluate --task TASK_ID --match contains --expected "Python"
python board.py review evaluate --task TASK_ID --match regex --expected "Python [0-9]+"
python board.py review evaluate --task TASK_ID --match exit-code-only
```

Optional selectors:

```powershell
--finish-event EVENT_ID
--command "python --version"
--no-record
```

## Event

Recorded event:

```text
event_type: result_evaluation
source: review-evaluator
```

Payload includes:

```text
finish_event_id
intent_event_id
command
match_mode
expected
passed
runner_exit
exit_code
artifact_refs
```

## Verification

Smoke command:

```powershell
python board.py review evaluate --task task_5299004065fa --match contains --expected Python --agent codex-review-smoke
```

Result:

```text
status: passed
event_id: evt_48d9dd62d51e
finish_event_id: evt_384c084f9a69
match_mode: contains
passed: true
```

