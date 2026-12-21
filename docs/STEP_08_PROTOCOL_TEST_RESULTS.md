# Step 08: Protocol Test Folder Result

## Objective

Test the Codex-first workflow in an isolated imaginary project outside the main project folder.

Test folder:

```text
C:\path\to\protocol-test
```

## Imaginary Project

Created a tiny Python temperature converter project:

```text
src/temperature.py
tests/test_temperature.py
README.md
AGENTS.md
board.py
src/shared_reasoning_board/
.codex/config.toml
.codex/hooks/pre_tool_use_board_guard.py
```

## Setup Fix

The copied `.codex/config.toml` initially pointed back to the original project hook path:

```text
C:\path\to\shared-reasoning-board\.codex\hooks\pre_tool_use_board_guard.py
```

It was fixed to point to the local isolated hook path:

```text
C:\path\to\protocol-test\.codex\hooks\pre_tool_use_board_guard.py
```

## Subagent Behavior

A subagent was asked to behave like a Codex worker. It read the project instructions and did not run the project test command directly.

It attempted to use:

```powershell
python board.py run --task task_aa02df3e2e42 -- python -m pytest tests
```

The subagent attempt was interrupted before completion, so the final run was completed manually through the same board command.

## Confirmed Board Flow

Task:

```text
task_aa02df3e2e42
```

Approved intent:

```text
evt_469ad8117091
```

Approval:

```text
appr_18759592736d
```

Board run result:

```text
start_event:  evt_fee36201c09a
finish_event: evt_0c77661107c3
artifact:     artifacts\task_aa02df3e2e42\evt_fee36201c09a.log
exit_code:    0
```

Pytest result:

```text
2 passed in 0.02s
```

## Confirmed Event Trail

The board recorded:

```text
intent_to_act
 -> tool_call_started
 -> tool_call_finished
```

This confirms the first active protocol loop works in an isolated project.

## Hook Smoke Test

Synthetic hook payloads confirmed:

```text
python --version -> block_direct_shell
python board.py run --task task_123 -- python --version -> allow_board_command
```

## Still Unproven

This test does not yet prove that Codex Desktop/CLI loaded and trusted the project-local hook in a live Codex session.

Remaining open items:

- Confirm real Codex hook stdin payload shape.
- Confirm Codex trust flow for project-local `.codex/config.toml` hooks.
- Confirm direct Bash commands are blocked inside a live Codex session.
- Replace absolute hook paths with a more portable project-local strategy if Codex supports it cleanly on Windows.

## Next Step

Step 09 should test the hook in a live Codex session or add a portable hook installer/config generator.
