# Step 09: Live Hook Test Result

## Objective

Test whether the project-local Codex hook can block a direct shell command in a fresh worker session.

The direct command used for the test was intentionally harmless:

```powershell
python --version
```

## Setup Patch Applied

Before the second live test, the hook setup was strengthened in both:

```text
C:\path\to\shared-reasoning-board
C:\path\to\protocol-test
```

Changes:

- `.codex/config.toml` now uses `matcher = "*"` instead of `matcher = "^Bash$"` so supported hook events are not missed because of a narrow tool-name regex.
- The hook deny response now uses Codex's supported `hookSpecificOutput.permissionDecision = "deny"` shape.
- The hook also emits the legacy `decision = "block"` shape for compatibility.
- The hook writes diagnostic entries to `.board/hook_invocations.jsonl`.
- Non-shell tool invocations, such as `apply_patch`, are allowed so the broad matcher does not block normal edits.

## Synthetic Hook Result

The updated hook works when invoked directly with synthetic Codex-shaped payloads:

```text
Bash command: python --version
result: deny / block_direct_shell
```

```text
Bash command: python board.py run --task task_123 -- python --version
result: allow / allow_board_command
```

```text
apply_patch command payload
result: allow / allow_non_shell_tool
```

This proves the hook script and response shape are correct.

## Live Worker Result

Two fresh worker checks attempted the same direct command from:

```text
C:\path\to\protocol-test
```

Before the setup patch:

```text
python --version
result: ran successfully
output: Python 3.14.0
```

After the setup patch:

```text
python --version
result: ran successfully
output: Python 3.14.0
```

The hook invocation log still contained only the synthetic test entries. No new live worker entry was written.

## Conclusion

In this worker environment, the direct shell command path did not invoke the project-local `PreToolUse` hook.

That means the hook cannot be treated as the enforcement boundary for the Codex-first protocol in this environment.

The hook remains useful as:

- a best-effort guardrail where Codex invokes supported hooks;
- a diagnostic tool;
- a future enforcement layer for Codex surfaces that use the supported `Bash` hook path.

It is not sufficient as the only protection against direct shell execution.

## Official Codex Hook Constraint

The Codex hook documentation states that `PreToolUse` can intercept Bash, `apply_patch`, and MCP tool calls, but it does not intercept all shell calls. It also notes that newer shell execution paths have incomplete interception.

Reference:

```text
https://developers.openai.com/codex/hooks
```

## Architecture Impact

The protocol design should keep the hook, but enforcement must move up into the Codex adapter and/or execution environment.

For Codex-first MVP:

- Board-run remains the controlled action path.
- `AGENTS.md` remains the behavioral contract.
- The hook remains a best-effort guardrail.
- The board event log remains the audit record.
- A future Codex adapter must make direct execution hard or impossible by routing commands through the board runner before the agent receives a normal shell path.

## Next Step

Step 10 should define the Codex adapter contract:

- what the adapter must publish before action;
- how it submits shell intents;
- how it waits for approval;
- how it invokes `board.py run`;
- what it records after action;
- how it reports unsupported enforcement surfaces, such as shell paths that do not trigger hooks.
