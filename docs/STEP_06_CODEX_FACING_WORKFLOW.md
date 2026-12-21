# Step 06: Codex-Facing Workflow

## Objective

Make the board workflow easy for Codex to follow.

This step adds:

- project-level `AGENTS.md` instructions
- `board intent shell` convenience command

The purpose is to reduce fragile hand-written JSON and give Codex a clear command path:

```text
publish intent -> human approval -> board run
```

## New Command

```powershell
python board.py intent shell --task TASK_ID --reason "Why this is needed" -- python --version
```

This creates an `intent_to_act` event with:

```json
{
  "action_type": "shell_command",
  "command": "python --version",
  "command_args": ["python", "--version"],
  "reason": "Why this is needed",
  "requires_approval": true
}
```

Because `requires_approval` is true by default, the board creates a pending approval record automatically.

## Codex Workflow

1. Create or identify a task.
2. Publish shell intent with `board intent shell`.
3. Wait for approval.
4. Run the approved command with `board run`.
5. Inspect events and artifacts.

## Important Limitation

`AGENTS.md` is instruction, not enforcement. The actual enforcement path is still `board run`. Future Codex hooks should block direct shell commands when possible.

## Next Step

Step 07 should add a direct-command detection/hook design for Codex, so direct shell calls can be rejected unless they go through `board run`.
