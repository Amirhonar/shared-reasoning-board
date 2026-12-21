# Step 15: Human Review CLI

## Objective

Add a focused human review surface for approvals and execution results.

Approval must remain outside the agent MCP toolset. This step keeps that boundary intact while making review easier and more informative than raw approval rows.

## New Commands

Show pending approvals with task and intent context:

```powershell
python board.py review pending
```

Show one approval request:

```powershell
python board.py review show APPROVAL_ID
```

Approve one pending request:

```powershell
python board.py review approve APPROVAL_ID --reason "Safe bounded command"
```

Reject one pending request:

```powershell
python board.py review reject APPROVAL_ID --reason "Reason for rejection"
```

Review task execution results and compare artifacts with expected output:

```powershell
python board.py review results --task TASK_ID
python board.py review results --task TASK_ID --include-artifact-text
```

## Review Output

`review pending` and `review show` include:

```text
approval id and status
task id, title, description, status
intent event id
agent id
source
command
command_args
reason
risk
expected_output
evidence
review_focus checklist
```

`review results` includes:

```text
approvals for the task
finished command events
runner_exit and exit_code
artifact paths
expected_output
artifact_contains_expected
result_state
stored artifacts
```

Result states include:

```text
matched_expected_output
missing_expected_output
not_checked
```

## Boundary

These commands are CLI-only human/supervisor controls. They are not exposed through MCP.

The board MCP server still exposes no approval-granting tool.

## Verification

Syntax check passed:

```powershell
python -m py_compile board.py board_mcp.py src\shared_reasoning_board\cli.py src\shared_reasoning_board\mcp_server.py src\shared_reasoning_board\storage.py
```

Smoke task:

```text
task_id: task_5299004065fa
title: Step 15 review smoke test
```

Approve path:

```text
intent_event_id: evt_96f66e254b1a
approval_id: appr_9a61e93eb431
decision: approved
decided_by: codex-review-smoke
runner_exit: 0
artifact: artifacts\task_5299004065fa\evt_d480757aa664.log
artifact_contains_expected: true
result_state: matched_expected_output
```

Artifact output:

```text
command: python --version
cwd: C:\path\to\shared-reasoning-board
exit_code: 0

--- stdout ---
Python 3.14.0
```

Reject path:

```text
intent_event_id: evt_8fec51bee9be
approval_id: appr_8c03328e592e
decision: rejected
decided_by: codex-review-smoke
pending_count_after_reject: 0
```

## Current Position

The protocol now has:

```text
Codex MCP cooperative adapter path
CLI fallback adapter path
human review CLI
approval boundary outside MCP
artifact/result comparison
```

Hard enforcement is still not proven while raw shell remains available.

## Next Step

Step 16 should add stronger result evaluation:

1. Store expected-output checks as first-class review events.
2. Support richer match modes such as contains, regex, exit-code-only, and custom verifier command.
3. Add a review summary command for recent tasks.
4. Keep approval authority outside agent MCP tools.
