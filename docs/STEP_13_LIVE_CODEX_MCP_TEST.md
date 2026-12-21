# Step 13: Live Codex MCP Workflow Test

## Objective

Prove that a real Codex CLI/Desktop-style session can load the project MCP server and complete a controlled workflow through board MCP tools.

This step tests the practical Codex-first path:

1. Codex sees the shared reasoning board MCP server.
2. Codex publishes external intent through MCP.
3. Human approval remains outside the agent toolset.
4. Codex checks approval through MCP.
5. Codex runs only the approved command through the board runner.
6. The board records intent, approval, execution, and artifact output.

## Trust Precondition

The first `codex mcp list` check did not show `shared_reasoning_board`; it only showed the default `node_repl` server.

The reason was that the project folder was not trusted, so project `.codex/config.toml` was not being loaded.

The user config was updated with:

```toml
[projects.'c:\path\to\shared-reasoning-board']
trust_level = "trusted"
```

After that, `codex mcp list` showed both:

```text
node_repl
shared_reasoning_board
```

`codex mcp get shared_reasoning_board` confirmed:

```text
enabled: true
transport: stdio
command: python
args: board_mcp.py
cwd: C:\path\to\shared-reasoning-board
enabled_tools: 10 board tools
```

`codex doctor --json` saw two MCP servers. Its remaining failure was `TERM=dumb`, which is unrelated to MCP loading.

## Live Board Status Test

A live Codex exec was run with project hooks disabled and the MCP tool approval mode overridden to approve for the test.

The agent was instructed to call only:

```text
shared_reasoning_board.board_status
```

Result:

```text
server: shared_reasoning_board
tool: board_status
current_proven_level: L1
```

This proves the MCP server is visible to a real Codex turn.

## Live Workflow Test

The next live Codex exec was instructed to use only `shared_reasoning_board` MCP tools and not run shell commands directly.

It called:

```text
create_task
publish_shell_intent
```

Recorded task:

```text
task_id: task_4524721097fb
title: Step 13 live MCP workflow test
```

Recorded intent:

```text
event_id: evt_c1c49a16efea
source: board-mcp
event_type: intent_to_act
command_args: ["python", "--version"]
enforcement_level: MCP-cooperative
hard_enforcement: false
```

The board created a pending approval:

```text
approval_id: appr_794b5fca63d3
status: pending
```

The approval was then made outside the MCP toolset:

```text
approval_id: appr_794b5fca63d3
status: approved
decided_by: codex-live-mcp-test
reason: Approved for Step 13 live Codex MCP workflow test
```

A second live Codex exec was instructed to use only MCP tools:

```text
check_approval
run_approved_shell
```

Result:

```text
approval_status: approved
runner_exit: 0
artifact_path: artifacts\task_4524721097fb\evt_8770f335f802.log
```

Recorded execution events:

```text
tool_call_started: evt_8770f335f802
tool_call_finished: evt_4f01094c1ed3
```

Artifact output:

```text
command: python --version
cwd: C:\path\to\shared-reasoning-board
exit_code: 0

--- stdout ---
Python 3.14.0
```

## What This Proves

For Codex, the first realistic adapter path is MCP-first:

```text
Codex visible work -> board MCP tools -> board DB/artifacts -> human/agent review
```

This does not expose hidden chain-of-thought. It does provide a live, structured, inspectable action path.

The board now has a real Codex path for:

- external intent publication
- approval checking
- approved command execution
- artifact capture
- replayable event history

## Current Boundary

This is cooperative enforcement, not hard enforcement.

Codex can call the MCP tools, and the protocol can make the correct path useful and visible. But if raw shell remains available, the board cannot prove that every possible action went through MCP.

Current position:

```text
L1: board-run path works
L2: best-effort hooks configured
MCP cooperative path: live Codex workflow proven
Hard enforcement: still not proven while raw shell remains available
Hidden reasoning access: not available
Visible external reasoning summaries: supported
```

## Design Decision

The Codex adapter should be treated as an MCP-cooperative adapter, not a hidden-reasoning adapter.

It should optimize for:

- making useful external reasoning summaries easy to publish
- making pre-action intent explicit
- making approvals visible
- running controlled actions through the board
- recording artifacts and event trails
- reporting gaps when direct action cannot be intercepted

It should not claim access to private reasoning or backend prompts.

## Next Step

Step 14 should turn this proof into a repeatable Codex adapter workflow:

1. Define the Codex MCP adapter operating rules.
2. Add a small session-start/status command for agents.
3. Add a concise "use board MCP first" playbook to `AGENTS.md`.
4. Add a repeatable smoke command that proves the MCP workflow still works after config changes.
