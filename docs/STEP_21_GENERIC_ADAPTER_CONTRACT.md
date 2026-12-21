# Step 21: Generic Adapter Contract

## Objective

Extract the Codex-specific adapter shape into a generic adapter contract that Claude Code and Antigravity can implement later.

## Added File

```text
adapter_contracts/generic_adapter_contract.v0.1.json
```

## Contract Position

The generic contract requires external coordination behavior, not private reasoning access.

Required boundaries:

```text
private_chain_of_thought_access: false
backend_prompt_access: false
approval_tool_exposed_to_agent: false
approval_authority: human_or_external_supervisor
```

Minimum lifecycle:

```text
adapter_session_started
intent_to_act
human_or_external_approval
policy_check
tool_call_started
tool_call_finished
result_evaluation
audit_replay
```

Required event surfaces:

```text
adapter_session_started
external_thought_summary
intent_to_act
policy_blocked_intent
tool_call_started
tool_call_finished
result_evaluation
adapter_enforcement_gap
```

## Next Adapter Targets

```text
Codex: implemented as MCP-cooperative adapter
Claude Code: future adapter
Antigravity: future adapter, likely using visible thought summaries where available
```

