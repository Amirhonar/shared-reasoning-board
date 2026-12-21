# Step 01: Foundation

## Objective

Create the minimum project foundation for the final-shape system without overbuilding.

This step is not trying to implement every agent adapter. It defines the first vertical slice and the immediate files/folders needed to start building.

## Key Decision

Do not use a file-only mock as the main proof.

A file-only mock can test vocabulary, but it cannot test the real risks:

- Whether pre-action state can be captured early enough.
- Whether tool/file actions can be gated.
- Whether agents can be forced to publish intent before action.
- Whether actual behavior can be compared against stated intent.

## First Vertical Slice

Start with one agent adapter first, preferably Codex or Claude Code.

The slice should demonstrate:

1. Agent receives a task.
2. Agent publishes `intent_to_act`.
3. Gatekeeper checks approval and file locks.
4. Controlled action is allowed or blocked.
5. Tool/file result is recorded.
6. Human can inspect intent, action, evidence, and verification.

## Initial Project Structure

Recommended structure:

```text
docs/
  architecture.md
  protocol.md
  adapters.md
  step_01_foundation.md

src/
  board/
  gatekeeper/
  adapters/
  cli/

schemas/
  events.schema.json
  tasks.schema.json
  approvals.schema.json
  locks.schema.json

tests/
artifacts/
```

## Next Step

Define the first technical design:

- Pick the first agent adapter.
- Choose the local runtime.
- Define the SQLite schema.
- Define the first CLI commands.
- Define what action the gatekeeper will control first.

