# Step 11: First Codex Adapter

## Objective

Implement the first Codex adapter helper around the existing board commands.

This step does not claim hard enforcement. Step 09 already proved direct shell can bypass hooks in the tested worker environment. The adapter therefore makes the approved path easy and explicit, while reporting the real enforcement level as `L1`.

## Implemented Commands

```powershell
python board.py adapter codex status
```

Reports:

- adapter version;
- project root;
- board database path;
- proven enforcement level;
- best-effort hook status;
- hook invocation log status;
- pending approval count;
- recent enforcement gap events.

```powershell
python board.py adapter codex gap --surface "..." --expected-control "..." --observed-behavior "..." --impact "..."
```

Records an `adapter_enforcement_gap` event.

```powershell
python board.py adapter codex shell --task TASK_ID --reason "..." -- COMMAND...
```

Behavior:

1. Normalizes the command as argv.
2. Checks whether the exact command already has approval.
3. If approved, runs through `board.py run`.
4. If pending, stops with `waiting_for_approval`.
5. If missing, publishes a new `intent_to_act` event and stops with `waiting_for_approval`.
6. If rejected, stops with `rejected` unless `--rerequest` is provided.

The command intentionally returns a nonzero exit code when it does not execute:

```text
4 = waiting for approval
5 = rejected
```

## Files Changed

```text
src/shared_reasoning_board/cli.py
src/shared_reasoning_board/storage.py
AGENTS.md
.codex/hooks/pre_tool_use_board_guard.py
docs/STEP_11_FIRST_CODEX_ADAPTER.md
```

The hook allow-list now includes `python board.py adapter ...`, so environments where hooks do fire will not block the adapter helper itself.

## Enforcement Position

Current adapter status remains:

```text
current_proven_level: L1
best_effort_configured_level: L2
hard_enforcement_level: null
```

This is deliberate. The adapter is useful now because it creates a clean, repeatable, auditable path. It is not yet a hard sandbox boundary.

## Verification

Syntax check passed:

```powershell
python -m py_compile board.py src\shared_reasoning_board\cli.py src\shared_reasoning_board\storage.py
```

Adapter status works and reports:

```text
current_proven_level: L1
best_effort_configured_level: L2
hard_enforcement_level: null
pending_approvals: 0
```

Smoke task:

```text
task_6983935ca83f
```

First adapter shell attempt:

```text
command: python --version
exit: 4
state: waiting_for_approval
status: not_executed
```

Approval:

```text
appr_a41b01b0df6a
decided_by: codex-smoke-test
```

Second adapter shell attempt:

```text
exit: 0
status: finished
runner_exit: 0
artifact: artifacts\task_6983935ca83f\evt_cdd874260831.log
```

Recorded event trail:

```text
intent_to_act
tool_call_started
tool_call_finished
```

Artifact output:

```text
Python 3.14.0
```

Gap reporting command was also tested and recorded:

```text
adapter_enforcement_gap: evt_b4bde86211da
```

## Next Step

Step 12 should add a small adapter-hosted execution wrapper or launcher so Codex receives the adapter as the normal shell surface instead of receiving direct shell access.


