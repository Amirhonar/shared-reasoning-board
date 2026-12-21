# Step 22: Claude Code Adapter

## Objective

Add a Claude Code adapter surface that follows the generic adapter contract without claiming hidden reasoning access.

## Added Contract

```text
adapter_contracts/claude_code_adapter_contract.v0.1.json
```

## Added Commands

```powershell
python board.py adapter claude-code status
python board.py adapter claude-code session-start --task TASK_ID
python board.py adapter claude-code visible-summary --task TASK_ID --summary "..."
python board.py adapter claude-code shell-intent --task TASK_ID --reason "..." -- COMMAND...
python board.py adapter claude-code gap --surface SURFACE --expected-control EXPECTED --observed-behavior OBSERVED --impact IMPACT
```

## Boundary

The adapter records visible external work-state only.

```text
private_chain_of_thought_access: false
backend_prompt_access: false
approval_tool_exposed: false
```

## Verification

Smoke task:

```text
task_id: task_e92bb011bd74
```

Recorded:

```text
adapter_session_started: evt_41fb574a8a59
external_thought_summary: evt_1c699a001834
intent_to_act: evt_01868958bb0c
approval: appr_c02d63ee98fd
tool_call_finished: evt_04c848959c3c
result_evaluation: evt_fb296889d52a
```

