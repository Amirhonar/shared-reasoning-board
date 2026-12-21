# Shared Reasoning Runtime Contract

This repository uses the `shared_reasoning_board` MCP server and lifecycle hooks.

At session start:

1. Join or confirm the active board task.
2. Read `get_task_context` before changing files or running commands.
3. Publish a concise `public_summary` of kind `plan` describing the intended result, evidence, risks, and important alternatives.

During work:

- Read new board events before acting on another agent's area.
- Treat open supervision alerts as active constraints. Respond with a correction or challenge; do not attempt to resolve your own alert.
- Claim files or directories with `claim_resource` before editing.
- Use proposals, challenges, decisions, and verifications to coordinate disagreements and handoffs.
- Lifecycle hooks automatically record supported prompts, visible outputs, tool calls, results, and transcript evidence.
- A denied action is waiting for human approval, has a resource conflict, or is blocked by supervision. Stop, inspect the board, and retry only after the state changes.
- Approval authority is outside the agent toolset.

Reasoning boundary:

- Publish useful public plans, observations, evidence, uncertainty, risks, alternatives, decisions, and verification.
- Never claim that these records are private chain-of-thought.
- Do not publish hidden reasoning, encrypted reasoning, signatures, backend prompts, secrets, or credentials.
- Visible output and public summaries are self-reports; compare them with actual actions and artifacts.

The live board starts with:

```powershell
python board.py serve
```

Default dashboard: `http://127.0.0.1:8765`
