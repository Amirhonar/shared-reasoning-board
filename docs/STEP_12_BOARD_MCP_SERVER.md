# Step 12: Shared Reasoning Board MCP Server

## Objective

Expose the shared reasoning board as an MCP server so Codex can use the board as a live tool/context surface during work.

This is stronger than prompt instructions because the agent can call structured tools and receive current board state. It is still not hard enforcement while raw shell remains available.

## Added Files

```text
board_mcp.py
src/shared_reasoning_board/mcp_server.py
```

## MCP Tools

The server exposes:

```text
board_status
create_task
list_tasks
publish_shell_intent
check_approval
run_approved_shell
list_events
read_artifact
record_enforcement_gap
publish_external_thought_summary
```

It intentionally does not expose an approval tool. Human approval remains outside the agent MCP toolset.

## Codex Config

Project `.codex/config.toml` now includes:

```toml
[mcp_servers.shared_reasoning_board]
command = "python"
args = ["board_mcp.py"]
cwd = "C:\\path\\to\\shared-reasoning-board"
default_tools_approval_mode = "prompt"
```

This should make the MCP server discoverable to Codex once the project config is trusted and loaded.

## Reasoning Access Boundary

The MCP server can receive and publish external reasoning summaries, including visible Antigravity/Gemini thought summaries, but it does not expose private chain-of-thought.

The event type for visible summaries is:

```text
external_thought_summary
```

Payloads include:

```text
raw_access: false
summary_access: true
signature_present: true/false
private_chain_of_thought: false
```

## Enforcement Position

Current state:

```text
L1: board-run path works
L2: best-effort hooks configured
MCP: structured cooperative tool/context surface added
Hard enforcement: still not proven while raw shell remains available
```

## Verification

Syntax check passed:

```powershell
python -m py_compile board.py board_mcp.py src\shared_reasoning_board\cli.py src\shared_reasoning_board\storage.py src\shared_reasoning_board\mcp_server.py
```

MCP stdio smoke test passed:

```text
server: shared-reasoning-board
version: 0.1.0
tool_count: 10
has_approval_tool: false
task_id: task_19440d1506c8
intent_state: waiting_for_approval
approval_decision: needs_human_review
thought_event_type: external_thought_summary
```

Approved MCP run smoke test passed:

```text
approval_id: appr_517bdcdf2bf5
run_status: finished
runner_exit: 0
artifact: artifacts\task_19440d1506c8\evt_d822d3b70cbd.log
artifact_contains_python: true
```

Recorded event trail:

```text
intent_to_act
external_thought_summary
tool_call_started
tool_call_finished
```
## Next Step

Step 13 should test whether Codex Desktop/CLI loads the project MCP server in a fresh trusted session and whether an agent can complete a small task using only board MCP tools plus human approval.

