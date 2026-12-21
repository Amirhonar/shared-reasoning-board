# Step 05: Approved Command Runner

## Objective

Add the first active command runner:

```text
board run --task TASK_ID -- command args...
```

The runner checks the gatekeeper before execution. It only runs the command when there is an approved `intent_to_act` for the exact rendered command string on the same task.

## New Command

```powershell
python board.py run --task TASK_ID -- python --version
```

## Behavior

1. Render the argv-style command into a command string.
2. Call the Step 04 gatekeeper check.
3. If not allowed, print the gate decision and do not run the command.
4. If allowed, record `tool_call_started`.
5. Run the command with `shell=False`.
6. Write stdout/stderr/metadata to an artifact log.
7. Record `tool_call_finished` with exit code, output sizes, and artifact reference.

## Important Limitations

- The runner does not use `shell=True`.
- Shell builtins such as `dir` may not work unless run through a shell explicitly in a future version.
- The command must match the approved intent exactly after argv rendering.
- This is not yet a Codex hook. It is the command path a Codex adapter or wrapper can call.

## Next Step

Step 06 should create Codex project instructions and a wrapper workflow that tells Codex to use `board run` for shell commands in this project.
