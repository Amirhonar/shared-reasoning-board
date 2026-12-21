# Project Charter: Shared External Reasoning and Agent Coordination Layer

## 1. Project Name

Shared External Reasoning and Agent Coordination Layer

Working name: Agent Blackboard Control Layer

## 2. Purpose

Build a coordination layer that lets independent coding agents, such as Claude Code, OpenAI Codex, and Google Antigravity, work together with shared observable reasoning, task state, evidence, and action control.

The goal is not to access private model cognition. The goal is to create a shared external work-state that agents must publish to and pass through before meaningful action.

## 3. Core Problem

Current agent tools can act powerfully but mostly operate in isolated loops. They may expose plans, summaries, tool calls, diffs, logs, and artifacts, but they do not expose full private chain-of-thought, hidden activations, backend prompts, or true internal decision state.

This creates several problems:

- Important reasoning may disappear before the user can inspect it.
- Final answers may not reveal the real uncertainty or decision tradeoffs.
- Multiple agents can duplicate work or edit the same files.
- Agents may act before their intent is reviewable.
- Existing shared files alone provide memory, not control.

## 4. Key Principle

We are not building shared private reasoning.

We are building shared external reasoning plus action coordination.

In practical terms:

- Agents publish structured intent, claims, evidence, risks, and verification.
- Agents record tool calls, file changes, artifacts, and decisions.
- Agents request locks or approval before sensitive actions.
- A shared coordination layer decides whether actions are allowed, blocked, or need review.

## 5. What We Can Access

Based on current public and documented surfaces:

- Claude Code: visible messages, plans, tool calls, edits, command output, transcripts, hooks, `CLAUDE.md`, MCP activity, memory and settings surfaces.
- Codex: threads, visible outputs, tool calls, file and command activity, plan updates, hooks, OTel/json events, `AGENTS.md`, `.codex/config.toml`, MCP/server traces.
- Antigravity: artifacts, task lists, implementation plans, screenshots, browser recordings, interaction steps, tool calls/results, optional thought summaries.

## 6. What We Cannot Access

The system must assume these are unavailable:

- Raw private chain-of-thought.
- Hidden activations.
- Model weights or attention states.
- Vendor backend system prompts.
- Vendor policy prompts.
- True private internal planning state.

Any design that depends on these is out of scope.

## 7. Required Architecture

The final system should have five layers.

### Layer 1: Central Board

A shared event and state store.

Initial recommended store:

- SQLite for structured events, state, locks, approvals, and tasks.
- File/artifact directory for screenshots, recordings, diffs, logs, and larger payloads.

### Layer 2: Reasoning Publication Protocol

Defines what agents must publish.

Core records:

- Observation
- Hypothesis
- Evidence
- Objection
- Intent to act
- Alternative considered
- Risk
- Open question
- Decision
- Verification result
- Blocker

### Layer 3: Action Control Protocol

Defines when agents are allowed to act.

Core states:

- proposed
- pending_review
- approved
- claimed
- executing
- verifying
- done
- blocked
- rejected

This layer is what prevents the board from becoming passive notes.

### Layer 4: Agent Adapters

Adapters translate each agent's native behavior into the shared protocol.

Claude Code adapter:

- Reads hooks and transcripts.
- Captures tool calls and results.
- Injects project instructions through `CLAUDE.md`.
- Enforces pre-action records where hooks allow.

Codex adapter:

- Reads hooks, OTel/json events, thread/tool activity, and MCP traces.
- Injects project instructions through `AGENTS.md` and config.
- Uses Codex MCP/server or CLI surfaces where useful.

Antigravity adapter:

- Reads artifacts, task plans, screenshots, recordings, and interaction steps where available.
- Uses project instruction files and documented artifact surfaces.
- Treats thought summaries as summaries, not raw reasoning.

### Layer 5: Gatekeeper

The gatekeeper enforces coordination rules.

It checks:

- Did the agent publish intent before action?
- Does the agent hold the required task or file lock?
- Is the action approved?
- Is another agent already working on the same files?
- Is the action destructive or high risk?
- Does the task require human review?

Without this layer, the project is only shared note-taking.

## 8. MVP Strategy

Start with the final architecture, but implement one narrow vertical slice.

Do not start with a file-only toy version as the main proof. A file-only version can test vocabulary, but it cannot test the hard parts: interception, timing, enforcement, and pre-action control.

Recommended first vertical slice:

1. Choose one agent, preferably Codex or Claude Code.
2. Build the central board with SQLite and artifact storage.
3. Define the first schema for tasks, intents, locks, events, and verification.
4. Build one adapter that captures visible tool/action events.
5. Require `intent_to_act` before file modification or shell execution where possible.
6. Add a simple CLI review command to approve, reject, or inspect pending actions.
7. Record the actual action result and compare it against the stated intent.

Once this works for one agent, add the second agent. Add Antigravity after the core coordination model is stable, because its publicly documented automation surfaces are less uniform.

## 9. Minimal Event Types

The first version should support these event types:

- `task_created`
- `observation_posted`
- `hypothesis_posted`
- `evidence_posted`
- `intent_to_act`
- `approval_requested`
- `approval_granted`
- `approval_rejected`
- `files_claimed`
- `tool_call_started`
- `tool_call_finished`
- `artifact_attached`
- `verification_reported`
- `decision_recorded`
- `blocker_reported`
- `task_completed`

## 10. Minimal Data Model

Core tables:

- `agents`
- `tasks`
- `events`
- `claims`
- `locks`
- `approvals`
- `artifacts`
- `decisions`
- `verifications`

Important event fields:

- `id`
- `timestamp`
- `agent_id`
- `task_id`
- `event_type`
- `summary`
- `payload_json`
- `source`
- `confidence`
- `related_files`
- `artifact_refs`
- `parent_event_id`

## 11. Human Review Requirements

The user must be able to inspect:

- What the agent intends to do before it acts.
- What evidence the agent is relying on.
- Which files it wants to touch.
- Which alternatives it rejected.
- What risk it sees.
- What action actually happened.
- Whether tests or verification passed.

The system should make it easy to argue with the agent before action, not only after the final answer.

## 12. Success Criteria

The first successful prototype should demonstrate:

- An agent publishes intent before a controlled action.
- The action can be approved or blocked.
- The agent cannot silently take the controlled action without a recorded intent.
- The board records the action result.
- A human can compare intended action, actual action, evidence, and verification.
- A second agent can read the board and continue without losing context.

## 13. Non-Goals

The project will not:

- Extract hidden system prompts.
- Expose private chain-of-thought.
- Decode encrypted reasoning blobs.
- Access hidden activations.
- Claim that summaries or artifacts are true internal thoughts.
- Depend on unsupported vendor internals.

## 14. Main Technical Risks

Risk 1: Pre-action capture may be late or incomplete.

Mitigation: Use hooks, wrappers, and approval gates around tool calls and file edits.

Risk 2: Agents may publish clean summaries that hide the real decision failure.

Mitigation: Require evidence, alternatives, risk, and exact intended action before approval.

Risk 3: Some tools may not expose enough event detail.

Mitigation: Treat each agent adapter differently and mark unsupported capabilities explicitly.

Risk 4: Coordination overhead may slow agents too much.

Mitigation: Apply strict gates only to high-risk actions, file edits, shell commands, and cross-agent conflicts.

Risk 5: File locks and approvals can become stale.

Mitigation: Add lease expiration, heartbeat events, and manual override.

## 15. Build Order

Recommended implementation order:

1. Define schemas for tasks, events, intents, approvals, locks, and artifacts.
2. Build central board service with SQLite.
3. Build CLI for posting, querying, approving, and rejecting events.
4. Build first adapter for one agent.
5. Add pre-action gate for file edits or shell commands.
6. Add verification event capture.
7. Add second agent adapter.
8. Add conflict detection across file locks and task ownership.
9. Add UI/dashboard if CLI is not enough.
10. Wrap the board as MCP after the core behavior works.

## 16. Final Design Statement

This project should be treated as a coordination and observability layer for agent teams.

Its value is not that it reveals private model thought. Its value is that it forces each agent to externalize enough structured working state before action that humans and other agents can inspect, challenge, coordinate, and verify decisions.

