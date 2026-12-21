# Step 23: Antigravity Adapter

## Objective

Add an Antigravity adapter surface for visible thought summaries and interaction trace style evidence.

## Added Contract

```text
adapter_contracts/antigravity_adapter_contract.v0.1.json
```

## Added Commands

```powershell
python board.py adapter antigravity status
python board.py adapter antigravity session-start --task TASK_ID
python board.py adapter antigravity thought-summary --task TASK_ID --summary "..."
python board.py adapter antigravity shell-intent --task TASK_ID --reason "..." -- COMMAND...
python board.py adapter antigravity gap --surface SURFACE --expected-control EXPECTED --observed-behavior OBSERVED --impact IMPACT
```

## Boundary

The adapter can record visible summaries when available, including whether a signature was present, but it does not claim raw hidden reasoning access.

```text
raw_access: false
private_chain_of_thought: false
summary_access: true
signature_present: true/false
```

## Verification

Smoke task:

```text
task_id: task_e92bb011bd74
```

Recorded:

```text
adapter_session_started: evt_504a4ecc0a68
external_thought_summary: evt_ad0e9fe9c60f
adapter_enforcement_gap: evt_e54d4e664c36
```

The gap records that local smoke only proves manually supplied visible summaries, not full live Antigravity trace capture.

