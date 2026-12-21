# Step 19: Command Policy Layer

## Objective

Add an explicit command policy layer before approval and execution.

The policy does not replace exact approval. It decides whether a command is even eligible to request approval or execute after approval.

## Added File

```text
policy/command_policy.v0.1.json
```

Current policy fields:

```text
blocked_executables
blocked_command_patterns
sensitive_path_patterns
allowed_readonly_executables
max_timeout_seconds
default_decision
```

## Added Commands

```powershell
python board.py policy show
python board.py policy check -- python --version
python board.py policy check -- rm -rf C:\tmp\not-real
```

## Verification

Allowed request path:

```text
command: python --version
decision: requires_exact_approval
allowed_to_request: true
allowed_to_execute_after_approval: true
```

Blocked request path:

```text
command: rm -rf C:\tmp\not-real
decision: blocked
matched_rule: blocked_executable rm
allowed_to_request: false
allowed_to_execute_after_approval: false
```

