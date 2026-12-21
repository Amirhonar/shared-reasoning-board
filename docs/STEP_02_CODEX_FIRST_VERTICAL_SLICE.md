# Step 02: Codex-First Vertical Slice

## Objective

Build the first final-shape vertical slice around OpenAI Codex.

This slice should test the real system risks:

- Can Codex publish useful intent before action?
- Can a controlled action be approved or blocked?
- Can the system record what Codex actually did?
- Can a human compare intent, evidence, action, and verification?

## Why Codex First

Codex is a good first adapter because it has several useful public surfaces:

- `AGENTS.md` for durable project instructions.
- `.codex/config.toml` for configuration.
- Hooks around lifecycle and tool activity.
- JSON/telemetry/event-style output surfaces.
- MCP/server mode for orchestration.
- Thread and tool-call records.

This does not mean Codex exposes private reasoning. It means Codex exposes enough observable work-state to build the first coordination path.

## First Controlled Action

The first gate should control shell commands, not arbitrary file edits.

Reason:

- Shell commands are easier to observe and classify.
- They can be high impact.
- Codex already works through command/tool execution loops.
- It gives a clean test for intent, approval, result capture, and verification.

First controlled action:

```text
Codex wants to run a shell command.
```

Before it runs, it must publish:

```text
intent_to_act
```

The gatekeeper checks approval policy and responds:

```text
approved | rejected | needs_human_review
```

## Minimal Flow

```text
1. User assigns a task to Codex.
2. Codex reads project instructions.
3. Before a shell command, Codex publishes intent_to_act.
4. Gatekeeper evaluates the intent.
5. If approved, command runs.
6. Adapter records tool_call_started.
7. Adapter records tool_call_finished.
8. Codex publishes verification_reported or blocker_reported.
9. Human reviews intent vs actual action.
```

## Required Records

### intent_to_act

```json
{
  "event_type": "intent_to_act",
  "agent_id": "codex",
  "task_id": "task_...",
  "summary": "Run tests for auth refresh behavior",
  "payload": {
    "action_type": "shell_command",
    "command": "npm test -- auth-refresh",
    "reason": "Need reproduction evidence before editing code",
    "evidence": ["User reported login timeout after token expiry"],
    "risk": "May run project test scripts; no file modification expected",
    "expected_output": "Failing or passing test output",
    "requires_approval": true
  }
}
```

### approval_decision

```json
{
  "event_type": "approval_decision",
  "agent_id": "gatekeeper",
  "task_id": "task_...",
  "payload": {
    "decision": "approved",
    "reason": "Read/test command with bounded scope",
    "approved_action_id": "evt_..."
  }
}
```

### tool_call_finished

```json
{
  "event_type": "tool_call_finished",
  "agent_id": "codex",
  "task_id": "task_...",
  "payload": {
    "action_type": "shell_command",
    "command": "npm test -- auth-refresh",
    "exit_code": 1,
    "result_summary": "Test failed due to stale token refresh timeout",
    "artifact_refs": ["artifacts/task_.../npm-test-auth-refresh.log"]
  }
}
```

## Minimal SQLite Tables

Do not overbuild the database yet.

Start with:

```text
agents
tasks
events
approvals
artifacts
```

Defer file locks until the second controlled action.

## First CLI Commands

The CLI should support:

```text
board init
board task create --title "..."
board event post --type intent_to_act --task TASK_ID --agent codex --payload JSON
board approvals list
board approvals approve APPROVAL_ID
board approvals reject APPROVAL_ID --reason "..."
board events list --task TASK_ID
board task show TASK_ID
```

## First Adapter Boundary

The first Codex adapter should not try to automate every Codex behavior.

It should only handle:

- Creating a task.
- Posting pre-command intent.
- Recording approval decision.
- Recording command result.
- Recording verification summary.

## Project Instructions For Codex

Create a project-level `AGENTS.md` later with rules like:

```text
Before running shell commands, publish intent_to_act to the board.
Do not run high-risk commands unless the board approval is approved.
After running a command, record tool_call_finished with exit code and summary.
If the command output is long, save it as an artifact and link it.
```

This instruction is not enough by itself. It is only one part of the adapter. The gatekeeper must still enforce where possible.

## Success Criteria

Step 02 is successful when we have a design clear enough to implement Step 03:

- The first controlled action is chosen.
- Required event types are known.
- Minimal tables are known.
- First CLI commands are known.
- Codex adapter scope is narrow.
- File locks and multi-agent conflict detection are intentionally deferred.

## Next Step

Step 03 should implement the local board skeleton:

- SQLite database creation.
- Minimal schema migrations.
- `board init`.
- `board task create`.
- `board event post`.
- `board events list`.
