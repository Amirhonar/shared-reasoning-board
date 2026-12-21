# Step 17: Review Summary

## Objective

Add a compact operational view across recent tasks.

## Added Command

```powershell
python board.py review summary --limit 10
```

The summary includes:

```text
pending approval count
per-task approval counts
result count
failed result count
evaluation count
failed evaluation count
last result
```

## Verification

Smoke command:

```powershell
python board.py review summary --limit 3
```

Result:

```text
pending_approval_count: 0
shown_task_count: 3
task_1c719368510b: Step 20 policy-aware MCP smoke
task_5299004065fa: Step 15 review smoke test
task_0cecb73c2551: Step 14 Codex MCP smoke test
```

