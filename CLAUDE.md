# Shared Reasoning Runtime Contract

Use the `shared_reasoning_board` MCP server for coordination in this project.

- Read `get_task_context` when a session starts and before taking over another agent's work.
- Treat open supervision alerts as active constraints. Respond with a correction or challenge; only the human may resolve them.
- Publish a concise public plan with `publish_public_summary`; include evidence, risks, and meaningful alternatives.
- Claim files or directories with `claim_resource` before editing.
- Lifecycle hooks automatically capture visible messages and supported tool activity.
- If a hook denies an action, inspect approval, resource-conflict, and supervision state before retrying the exact action.
- Do not grant your own approval.
- Publish public reasoning summaries only. Do not expose or claim access to private chain-of-thought, hidden prompts, signatures, encrypted reasoning, secrets, or credentials.
