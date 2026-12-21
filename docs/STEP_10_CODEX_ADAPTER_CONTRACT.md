# Step 10: Codex Adapter Contract

## Objective

Define what a Codex adapter must do now that Step 09 proved hooks are best-effort in this environment.

The adapter is not a way to read private chain-of-thought, hidden prompts, or model internals. It is a coordination boundary around observable work:

- declared intent;
- evidence and assumptions;
- requested action;
- approval state;
- actual execution;
- command output and artifacts;
- enforcement gaps.

## Current Evidence

The board workflow is working:

```text
intent_to_act -> approval -> tool_call_started -> tool_call_finished
```

The live hook workflow is not a hard boundary in the tested worker environment:

```text
python --version
result: ran directly
hook log: no live invocation
```

Therefore the Codex adapter must treat hooks as best-effort guardrails, not as the final enforcement mechanism.

## Adapter Responsibility

A Codex adapter must sit between Codex and project actions where possible.

It must make the approved board path the normal path:

```powershell
python board.py intent shell --task TASK_ID --reason "..." -- COMMAND...
python board.py approvals list --status pending
python board.py run --task TASK_ID -- COMMAND...
```

It must also publish when it cannot enforce a boundary.

This is important: an honest `adapter_enforcement_gap` event is better than pretending the adapter has control it does not have.

## Enforcement Levels

The contract uses levels so we can be honest per environment.

```text
L0: instructions only
L1: board-run path available and used
L2: best-effort hooks active
L3: adapter-hosted shell, direct shell unavailable to the agent
L4: sandbox or OS policy prevents direct execution except through adapter
```

Current Codex Desktop worker test result:

```text
minimum proven level: L1
best-effort configured level: L2
hard enforcement level: not proven
```

## Required Publications

Before a shell action, the adapter must publish an `intent_to_act` event with:

- `action_type = shell_command`
- exact rendered command
- argv array
- task id
- agent id
- reason
- expected output
- risk
- evidence references, if any
- whether approval is required

Before execution, the adapter must confirm one of:

- approved intent found;
- matching intent pending;
- matching intent rejected;
- no matching intent found.

Execution must happen through:

```powershell
python board.py run --task TASK_ID -- COMMAND...
```

The board runner already records:

- `tool_call_started`
- `tool_call_finished`
- exit code
- runner exit
- stdout/stderr artifact
- approved intent reference

## Required Gap Reporting

The adapter must publish `adapter_enforcement_gap` when:

- direct shell access exists outside the adapter;
- hooks are configured but not invoked;
- hook payload shape is unknown;
- the adapter cannot confirm that a command was blocked;
- the agent used a tool path that is not visible to the adapter.

Minimum payload:

```json
{
  "surface": "codex_shell",
  "expected_control": "PreToolUse hook",
  "observed_behavior": "direct command ran without hook invocation",
  "impact": "direct shell cannot be treated as blocked",
  "recommended_level": "L1 until adapter-hosted shell exists"
}
```

## Codex Adapter States

The adapter should expose these states:

```text
idle
intent_published
waiting_for_approval
approved
running_via_board
finished
blocked
rejected
enforcement_gap
error
```

## Shell Action Lifecycle

1. Receive a requested command from Codex-visible workflow.
2. Normalize the command as argv, not a shell string.
3. Publish `intent_to_act`.
4. Stop and wait for approval if approval is required.
5. Re-check the exact command with `board.py gate check-shell`.
6. Execute only with `board.py run`.
7. Return the board result to the agent.
8. Publish `adapter_enforcement_gap` if any direct or unobserved execution path was available.

## File Edit Lifecycle

The current board implementation controls shell commands first. File edits are not yet gated.

For now, Codex file edits are observable only through normal diff/review surfaces, not hard-controlled by the board.

Future adapter work should add:

- `intent file-edit`
- expected files
- diff preview artifact
- approval for risky edits
- post-edit diff artifact

## Minimum Codex MVP Contract

For the next implementation step, a Codex adapter is compliant if it can:

- create or reuse a board task;
- publish shell intents;
- detect approval status;
- run approved commands through `board.py run`;
- show the latest command artifact;
- publish `adapter_enforcement_gap` when hard control is not available;
- report its enforcement level as `L1` or `L2`, not stronger.

## Non-Goals

The adapter must not claim to expose:

- private chain-of-thought;
- hidden system prompts;
- backend prompts;
- encrypted reasoning items;
- model activations;
- full internal planning state.

## Next Step

Step 11 should implement the first adapter helper command.

Recommended command shape:

```powershell
python board.py adapter codex status
python board.py adapter codex shell --task TASK_ID --reason "..." -- COMMAND...
```

The first version can be a helper around existing board commands. Hard enforcement can come later through an adapter-hosted execution environment.
