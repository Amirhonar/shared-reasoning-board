# Step 14: Codex MCP Adapter Workflow

## Objective

Turn the Step 13 live Codex MCP proof into a repeatable Codex adapter workflow.

This step adds a session contract, exposes it through both CLI and MCP, updates the agent playbook, and adds a repeatable smoke command.

## Added Adapter Contract

New contract:

```text
adapter_contracts/codex_adapter_contract.v0.2.json
```

Version `0.2` defines Codex as an MCP-cooperative adapter:

```text
preferred_surface: shared_reasoning_board MCP server
fallback_surface: board CLI adapter
hidden reasoning access: false
approval tool exposed: false
MCP cooperative path: proven
```

## New CLI Commands

Session start:

```powershell
python board.py adapter codex session-start
```

With a task, it records:

```text
event_type: adapter_session_started
```

Status now reports:

```text
version: 0.2
mcp_cooperative_path: proven
recommended_surface: shared_reasoning_board
```

Repeatable MCP smoke:

```powershell
python board.py adapter codex smoke-mcp
```

The smoke command starts the MCP server over stdio, verifies required tools, creates a task through MCP, publishes shell intent through MCP, approves externally through the board store, checks approval through MCP, runs the approved command through MCP, and reads the artifact through MCP.

The MCP server still exposes no approval-granting tool.

## New MCP Tool

The MCP server now exposes:

```text
codex_session_start
```

This returns the Codex adapter operating contract as structured data. If `task_id` is provided, it records an `adapter_session_started` event.

The project Codex config enables the tool:

```text
codex_session_start
```

## Operating Workflow

Codex should follow this sequence when MCP is available:

1. Call `codex_session_start`.
2. Create or choose a task.
3. Call `publish_shell_intent` with exact `command_args`.
4. Stop while human approval is pending.
5. After approval, call `check_approval`.
6. If approved, call `run_approved_shell`.
7. Inspect `list_events` and `read_artifact`.
8. Report results without claiming private reasoning access.

## Verification

Syntax check passed:

```powershell
python -m py_compile board.py board_mcp.py src\shared_reasoning_board\cli.py src\shared_reasoning_board\mcp_server.py src\shared_reasoning_board\storage.py
```

Adapter status passed:

```powershell
python board.py adapter codex status
```

Session contract passed:

```powershell
python board.py adapter codex session-start
```

Repeatable MCP smoke passed:

```text
status: passed
server: shared-reasoning-board 0.2.0
tool_count: 11
approval_tool_exposed: false
session_mode: MCP-cooperative
task_id: task_0cecb73c2551
approval_id: appr_96aa304f6739
runner_exit: 0
artifact_path: artifacts\task_0cecb73c2551\evt_c41cb5ff4765.log
artifact_contains_expected: true
```

Artifact output:

```text
command: python --version
cwd: C:\path\to\shared-reasoning-board
exit_code: 0

--- stdout ---
Python 3.14.0
```

Codex config check passed:

```text
enabled_tools: codex_session_start, board_status, create_task, list_tasks, publish_shell_intent, check_approval, run_approved_shell, list_events, read_artifact, record_enforcement_gap, publish_external_thought_summary
```

## Current Boundary

This is still cooperative enforcement.

The protocol now has a repeatable Codex MCP workflow, but hard enforcement is not proven while raw shell remains available. The adapter should keep recording enforcement gaps when direct actions cannot be intercepted.

## Next Step

Step 15 should add a human review surface:

1. Summarize pending approvals.
2. Show intent, risk, expected output, and evidence.
3. Approve or reject from a focused review command.
4. Show artifacts and compare expected output with actual result.
