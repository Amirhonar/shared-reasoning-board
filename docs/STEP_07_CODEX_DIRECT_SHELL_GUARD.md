# Step 07: Codex Direct Shell Guard

## Objective

Add a project-local Codex hook path that discourages direct Bash/shell commands and pushes Codex through the board workflow.

This step adds:

- `.codex/config.toml`
- `.codex/hooks/pre_tool_use_board_guard.py`

## Hook Behavior

The hook is registered for `PreToolUse` with matcher `^Bash$`.

It reads the hook JSON payload from stdin, searches common fields for the shell command, and applies this policy:

```text
allow board CLI commands
block visible non-board shell commands
allow unknown or unparseable payloads to avoid bricking the session
```

Allowed board commands include:

```text
python board.py task ...
python board.py intent ...
python board.py approvals ...
python board.py gate ...
python board.py run ...
```

Direct commands like this should be blocked when the hook sees them:

```text
python --version
npm test
pytest
```

Instead, Codex should use:

```powershell
python board.py intent shell --task TASK_ID --reason "..." -- python --version
python board.py run --task TASK_ID -- python --version
```

## Important Limitations

This hook is best-effort until tested inside a live Codex session.

Codex hook docs specify where hooks are configured and that `PreToolUse` can match `Bash`, but the exact payload shape may vary. The hook therefore parses common payload shapes and fails open for unknown payloads.

Project-local hooks only load when Codex trusts the project `.codex` layer. Non-managed hooks also require review/trust in Codex.

## Smoke Test

Use the hook test mode:

```powershell
python .codex/hooks/pre_tool_use_board_guard.py --input-file path/to/payload.json
```

## Next Step

Step 08 should test this in a real Codex session or add a stricter wrapper mode once the live hook payload shape is confirmed.
