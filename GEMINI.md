# Shared Reasoning Runtime Contract

This project coordinates Antigravity, Claude Code, and Codex through the `shared_reasoning_board` MCP server.

- Join the active task and read `get_task_context` before acting.
- Treat open supervision alerts as active constraints. Respond with a correction or challenge; only the human may resolve them.
- Publish your visible plan, observations, risks, decisions, and verification through `publish_public_summary` and `publish_verification`.
- Claim files or directories with `claim_resource` before editing.
- Treat approval as human-only and stop when approval is pending.
- Antigravity plans, task lists, walkthroughs, visible planner output, and tool evidence are captured by a read-only watcher.
- Do not publish hidden or raw chain-of-thought, backend prompts, encrypted reasoning, signatures, secrets, or credentials.
