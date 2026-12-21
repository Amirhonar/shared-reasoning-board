# Step 20: Stronger Gatekeeper

## Objective

Apply policy checks inside the actual gatekeeper paths, not just as advisory output.

## Updated Paths

Policy now applies to:

```text
board.py intent shell
board.py adapter codex shell
board.py gate check-shell
board.py run
shared_reasoning_board.publish_shell_intent
shared_reasoning_board.check_approval
shared_reasoning_board.run_approved_shell
```

If policy blocks a command, the board records:

```text
event_type: policy_blocked_intent
source: policy-gatekeeper
requires_approval: false
```

An approved-but-policy-blocked command will still not run through the board runner.

## Verification

Policy-blocked smoke:

```powershell
python board.py intent shell --task task_5299004065fa --reason "Verify policy-blocked intent path" --risk "Should be blocked before approval" --expected-output "No approval should be created" -- rm -rf C:\tmp\not-real
```

Result:

```text
status: policy_blocked
event_id: evt_8b9f75093ec8
approval created: false
pending_count: 0
```

MCP smoke still passed after policy integration:

```text
task_id: task_1c719368510b
title: Step 20 policy-aware MCP smoke
runner_exit: 0
artifact_contains_expected: true
approval_tool_exposed: false
```

