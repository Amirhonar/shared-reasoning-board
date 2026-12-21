from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from .storage import BoardStore


CODEX_ADAPTER_VERSION = "0.2"
CODEX_MCP_SERVER_NAME = "shared_reasoning_board"
CODEX_MCP_WORKFLOW_TOOLS = [
    "codex_session_start",
    "board_status",
    "create_task",
    "publish_shell_intent",
    "check_approval",
    "run_approved_shell",
    "list_events",
    "read_artifact",
    "record_enforcement_gap",
    "publish_external_thought_summary",
]
CODEX_OPERATING_RULES = [
    "Start by reading the Codex adapter session contract.",
    "Create or reuse a board task before controlled project action.",
    "Publish exact shell intent before execution.",
    "Wait for human approval outside the agent MCP toolset.",
    "Check approval for the exact command before execution.",
    "Run approved shell commands through the board runner or MCP runner.",
    "Read events and artifacts after execution before claiming success.",
    "Record an enforcement gap when direct action cannot be intercepted.",
]
EXTERNAL_ADAPTERS = {
    "claude-code": {
        "agent_id": "claude_code",
        "display_name": "Claude Code",
        "version": "0.1",
        "mode": "external-cooperative",
        "preferred_surface": "board CLI or MCP if available",
        "summary_tool_name": "visible-summary",
        "visible_summary_supported": True,
        "caveat": "This adapter records visible external work-state only; it does not expose Claude private chain-of-thought or hidden prompts.",
    },
    "antigravity": {
        "agent_id": "antigravity",
        "display_name": "Antigravity",
        "version": "0.1",
        "mode": "external-visible-summary",
        "preferred_surface": "visible thought summary or interaction trace export",
        "summary_tool_name": "thought-summary",
        "visible_summary_supported": True,
        "caveat": "This adapter can record visible thought summaries when the product exposes them; it does not claim raw hidden reasoning access.",
    },
}
DEFAULT_COMMAND_POLICY = {
    "version": "0.1",
    "default_decision": "requires_exact_approval",
    "blocked_executables": [
        "del",
        "erase",
        "format",
        "rd",
        "rmdir",
        "rm",
        "remove-item",
    ],
    "blocked_command_patterns": [
        "git reset --hard*",
        "git clean *",
        "*Remove-Item* -Recurse*",
        "*Remove-Item* -Force*",
        "* rm -rf *",
        "cmd /c del *",
        "cmd /c rmdir *",
        "powershell* Remove-Item *",
    ],
    "sensitive_path_patterns": [
        "*\\.ssh\\*",
        "*\\.aws\\*",
        "*\\.azure\\*",
        "*\\.gcloud\\*",
        "*id_rsa*",
        "*credentials*",
        "*secrets*",
    ],
    "allowed_readonly_executables": [
        "python",
        "git",
        "rg",
        "get-content",
        "get-childitem",
    ],
    "max_timeout_seconds": 300,
}


def default_db_path() -> Path:
    return Path.cwd() / ".board" / "board.db"


def print_json(value: Any) -> None:
    print(json.dumps(value, indent=2, sort_keys=True))


def install_antigravity_hook(store: BoardStore, workspace: Path) -> dict[str, Any]:
    workspace_root = workspace.resolve()
    hook_path = workspace_root / ".agents" / "hooks.json"
    hook_path.parent.mkdir(parents=True, exist_ok=True)
    existing: dict[str, Any] = {}
    if hook_path.exists():
        try:
            loaded = json.loads(hook_path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid existing Antigravity hooks JSON: {exc}") from exc
        if not isinstance(loaded, dict):
            raise ValueError("Existing Antigravity hooks file must contain a JSON object")
        existing = loaded

    board_hook = store.paths.root / "board_hook.py"
    if not board_hook.exists():
        raise ValueError(f"Shared Reasoning hook script not found: {board_hook}")
    launcher_path = hook_path.parent / "shared_reasoning_board_hook.py"
    launcher_path.write_text(
        "from pathlib import Path\n"
        "import runpy\n"
        "import sys\n\n"
        f"BOARD_HOOK = Path({str(board_hook)!r})\n"
        "sys.argv = [str(BOARD_HOOK), '--runtime', 'antigravity']\n"
        "runpy.run_path(str(BOARD_HOOK), run_name='__main__')\n",
        encoding="utf-8",
    )
    command = f"{sys.executable} {launcher_path.name}"
    existing["shared-reasoning-board"] = {
        "enabled": True,
        "PreToolUse": [
            {
                "matcher": "*",
                "hooks": [
                    {
                        "type": "command",
                        "command": command,
                        "timeout": 15,
                    }
                ],
            }
        ],
    }
    hook_path.write_text(json.dumps(existing, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    return {
        "installed": True,
        "workspace": str(workspace_root),
        "hook_path": str(hook_path),
        "launcher_path": str(launcher_path),
        "command": command,
        "hook_name": "shared-reasoning-board",
        "matcher": "*",
    }


def parse_payload(args: argparse.Namespace) -> dict[str, Any]:
    if getattr(args, "payload_file", None):
        text = Path(args.payload_file).read_text(encoding="utf-8-sig")
    else:
        text = getattr(args, "payload", "{}") or "{}"
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Invalid JSON payload: {exc}") from exc
    if not isinstance(value, dict):
        raise SystemExit("Payload must be a JSON object")
    return value


def normalize_command_args(command_args: list[str]) -> list[str]:
    if command_args and command_args[0] == "--":
        command_args = command_args[1:]
    if not command_args:
        raise SystemExit("Missing command. Use: board run --task TASK_ID -- command args...")
    return command_args


def render_command(command_args: list[str]) -> str:
    return subprocess.list2cmdline(command_args)


def command_executable(command_args: list[str]) -> str:
    if not command_args:
        return ""
    return Path(command_args[0]).name.lower()


def load_command_policy(store: BoardStore) -> dict[str, Any]:
    # A site policy file (v0.2) wins when present; v0.1 stays as the stock fallback.
    policy_path = store.paths.root / "policy" / "command_policy.v0.2.json"
    if not policy_path.exists():
        policy_path = store.paths.root / "policy" / "command_policy.v0.1.json"
    if not policy_path.exists():
        return DEFAULT_COMMAND_POLICY
    try:
        policy = json.loads(policy_path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid command policy JSON: {exc}") from exc
    if not isinstance(policy, dict):
        raise ValueError("Command policy must be a JSON object")
    merged = dict(DEFAULT_COMMAND_POLICY)
    merged.update(policy)
    return merged


def evaluate_command_policy(
    store: BoardStore,
    *,
    command_args: list[str],
    command_text: str,
    timeout: int | None = None,
) -> dict[str, Any]:
    policy = load_command_policy(store)
    executable = command_executable(command_args)
    normalized_text = command_text.lower()
    blocked_executables = {str(item).lower() for item in policy.get("blocked_executables", [])}
    if executable in blocked_executables:
        return {
            "policy_version": policy.get("version", "unknown"),
            "decision": "blocked",
            "allowed_to_request": False,
            "allowed_to_execute_after_approval": False,
            "reason": f"Executable is blocked by policy: {executable}",
            "matched_rule": {"type": "blocked_executable", "value": executable},
        }

    for pattern in policy.get("blocked_command_patterns", []):
        pattern_text = str(pattern).lower()
        if fnmatch.fnmatch(normalized_text, pattern_text):
            return {
                "policy_version": policy.get("version", "unknown"),
                "decision": "blocked",
                "allowed_to_request": False,
                "allowed_to_execute_after_approval": False,
                "reason": f"Command matches blocked policy pattern: {pattern}",
                "matched_rule": {"type": "blocked_command_pattern", "value": pattern},
            }

    joined_args = "\n".join(str(item) for item in command_args).lower()
    for pattern in policy.get("sensitive_path_patterns", []):
        pattern_text = str(pattern).lower()
        if fnmatch.fnmatch(joined_args, pattern_text):
            return {
                "policy_version": policy.get("version", "unknown"),
                "decision": "blocked",
                "allowed_to_request": False,
                "allowed_to_execute_after_approval": False,
                "reason": f"Command touches a sensitive path pattern: {pattern}",
                "matched_rule": {"type": "sensitive_path_pattern", "value": pattern},
            }

    max_timeout = policy.get("max_timeout_seconds", 300)
    if isinstance(timeout, int) and isinstance(max_timeout, int) and timeout > max_timeout:
        return {
            "policy_version": policy.get("version", "unknown"),
            "decision": "blocked",
            "allowed_to_request": False,
            "allowed_to_execute_after_approval": False,
            "reason": f"Timeout {timeout}s exceeds policy max {max_timeout}s",
            "matched_rule": {"type": "max_timeout_seconds", "value": max_timeout},
        }

    return {
        "policy_version": policy.get("version", "unknown"),
        "decision": "requires_exact_approval",
        "allowed_to_request": True,
        "allowed_to_execute_after_approval": True,
        "reason": "No blocking policy matched; exact command approval is still required.",
        "matched_rule": None,
    }


def check_shell_command_with_policy(
    store: BoardStore,
    *,
    task_id: str,
    command_args: list[str],
    timeout: int | None = None,
) -> dict[str, Any]:
    command_text = render_command(command_args)
    policy_decision = evaluate_command_policy(
        store,
        command_args=command_args,
        command_text=command_text,
        timeout=timeout,
    )
    if not policy_decision["allowed_to_execute_after_approval"]:
        return {
            "allowed": False,
            "decision": "policy_blocked",
            "task_id": task_id,
            "command": command_text,
            "reason": policy_decision["reason"],
            "policy": policy_decision,
        }
    gate = store.check_shell_command(task_id, command_text)
    gate["policy"] = policy_decision
    return gate


def build_codex_adapter_status(store: BoardStore) -> dict[str, Any]:
    hook_config = store.paths.root / ".codex" / "config.toml"
    hook_log = store.paths.root / ".board" / "hook_invocations.jsonl"
    mcp_configured = False
    if hook_config.exists():
        try:
            mcp_configured = "shared_reasoning_board" in hook_config.read_text(encoding="utf-8-sig")
        except OSError:
            mcp_configured = False
    recent_gaps = [
        event
        for event in store.list_events(limit=100)
        if event["event_type"] == "adapter_enforcement_gap"
    ][:5]
    return {
        "adapter": "codex",
        "version": CODEX_ADAPTER_VERSION,
        "state": "idle",
        "project_root": str(store.paths.root),
        "board_db": str(store.paths.db_path),
        "current_proven_level": "L1",
        "best_effort_configured_level": "L2" if hook_config.exists() else "L1",
        "mcp_cooperative_path": "proven" if mcp_configured else "not_configured",
        "recommended_surface": CODEX_MCP_SERVER_NAME if mcp_configured else "board CLI",
        "hard_enforcement_level": None,
        "hook": {
            "config_path": str(hook_config),
            "config_exists": hook_config.exists(),
            "invocation_log_path": str(hook_log),
            "invocation_log_exists": hook_log.exists(),
            "invocation_count": read_hook_invocation_count(store),
        },
        "mcp": {
            "server": CODEX_MCP_SERVER_NAME,
            "configured_in_project": mcp_configured,
            "approval_tool_exposed": False,
            "workflow_tools": CODEX_MCP_WORKFLOW_TOOLS,
        },
        "pending_approvals": len(store.list_approvals(status="pending")),
        "recent_enforcement_gaps": recent_gaps,
        "caveat": "Direct shell access is not proven blocked in this environment; use the board MCP runner or board-run for auditable execution.",
    }


def build_codex_session_contract(store: BoardStore) -> dict[str, Any]:
    return {
        "adapter": "codex",
        "version": CODEX_ADAPTER_VERSION,
        "mode": "MCP-cooperative",
        "preferred_surface": CODEX_MCP_SERVER_NAME,
        "operating_rules": CODEX_OPERATING_RULES,
        "shell_workflow": [
            "create_task or choose an existing task",
            "publish_shell_intent with exact command_args, reason, expected_output, and risk",
            "stop while approval is pending",
            "after human approval, call check_approval for the exact command_args",
            "if approved, call run_approved_shell for the exact command_args",
            "inspect list_events and read_artifact before final reporting",
        ],
        "reasoning_boundary": {
            "private_chain_of_thought_access": False,
            "backend_prompt_access": False,
            "visible_external_reasoning_summaries_supported": True,
            "external_summary_tool": "publish_external_thought_summary",
            "claim": "This adapter coordinates visible work-state; it does not expose hidden reasoning.",
        },
        "approval_boundary": {
            "agent_can_request_approval": True,
            "agent_can_grant_approval": False,
            "approval_tool_exposed": False,
            "approval_channel": "human or external supervisor outside MCP",
        },
        "status": build_codex_adapter_status(store),
    }


def start_codex_adapter_session(
    store: BoardStore,
    *,
    task_id: str | None,
    agent: str,
    summary: str,
    source: str,
) -> dict[str, Any]:
    contract = build_codex_session_contract(store)
    event = None
    if task_id:
        event = store.post_event(
            event_type="adapter_session_started",
            agent_id=agent,
            task_id=task_id,
            summary=summary or "Codex adapter session started",
            payload={
                "adapter": "codex",
                "adapter_version": CODEX_ADAPTER_VERSION,
                "mode": contract["mode"],
                "preferred_surface": contract["preferred_surface"],
                "operating_rules": contract["operating_rules"],
                "reasoning_boundary": contract["reasoning_boundary"],
                "approval_boundary": contract["approval_boundary"],
            },
            source=source,
        )
    return {"session": contract, "event": event}


def get_external_adapter_config(adapter_name: str) -> dict[str, Any]:
    config = EXTERNAL_ADAPTERS.get(adapter_name)
    if not config:
        raise ValueError(f"Unsupported adapter: {adapter_name}")
    return config


def build_external_adapter_status(store: BoardStore, adapter_name: str) -> dict[str, Any]:
    config = get_external_adapter_config(adapter_name)
    recent_events = [
        event
        for event in store.list_events(limit=100)
        if event["agent_id"] == config["agent_id"] or event["source"] == f"{adapter_name}-adapter"
    ][:10]
    return {
        "adapter": adapter_name,
        "agent_id": config["agent_id"],
        "display_name": config["display_name"],
        "version": config["version"],
        "mode": config["mode"],
        "preferred_surface": config["preferred_surface"],
        "current_proven_level": "L0",
        "best_effort_configured_level": "L1",
        "hard_enforcement_level": None,
        "visible_summary_supported": config["visible_summary_supported"],
        "approval_tool_exposed": False,
        "pending_approvals": len(store.list_approvals(status="pending")),
        "recent_events": recent_events,
        "caveat": config["caveat"],
    }


def build_external_adapter_session_contract(store: BoardStore, adapter_name: str) -> dict[str, Any]:
    config = get_external_adapter_config(adapter_name)
    return {
        "adapter": adapter_name,
        "agent_id": config["agent_id"],
        "display_name": config["display_name"],
        "version": config["version"],
        "mode": config["mode"],
        "preferred_surface": config["preferred_surface"],
        "operating_rules": [
            "Create or reuse a board task before controlled project action.",
            "Publish visible external work-state; do not claim private chain-of-thought access.",
            "Publish shell intent before execution.",
            "Wait for human approval outside the agent toolset.",
            "Run commands through board-controlled runners where available.",
            "Record external summaries, artifacts, evaluations, and enforcement gaps.",
        ],
        "reasoning_boundary": {
            "private_chain_of_thought_access": False,
            "backend_prompt_access": False,
            "visible_external_reasoning_summaries_supported": config["visible_summary_supported"],
            "claim": config["caveat"],
        },
        "approval_boundary": {
            "agent_can_request_approval": True,
            "agent_can_grant_approval": False,
            "approval_tool_exposed": False,
            "approval_channel": "human or external supervisor outside agent tools",
        },
        "status": build_external_adapter_status(store, adapter_name),
    }


def external_adapter_status(store: BoardStore, args: argparse.Namespace) -> int:
    print_json(build_external_adapter_status(store, args.adapter_name))
    return 0


def external_adapter_session_start(store: BoardStore, args: argparse.Namespace) -> int:
    config = get_external_adapter_config(args.adapter_name)
    contract = build_external_adapter_session_contract(store, args.adapter_name)
    event = None
    if args.task:
        event = store.post_event(
            event_type="adapter_session_started",
            agent_id=args.agent or config["agent_id"],
            task_id=args.task,
            summary=args.summary or f"{config['display_name']} adapter session started",
            payload={
                "adapter": args.adapter_name,
                "adapter_version": config["version"],
                "mode": contract["mode"],
                "preferred_surface": contract["preferred_surface"],
                "operating_rules": contract["operating_rules"],
                "reasoning_boundary": contract["reasoning_boundary"],
                "approval_boundary": contract["approval_boundary"],
            },
            source=f"{args.adapter_name}-adapter",
        )
    print_json({"session": contract, "event": event})
    return 0


def external_adapter_summary(store: BoardStore, args: argparse.Namespace) -> int:
    config = get_external_adapter_config(args.adapter_name)
    event = store.post_event(
        event_type="external_thought_summary",
        agent_id=args.agent or config["agent_id"],
        task_id=args.task,
        summary=args.event_summary or f"External visible summary from {config['display_name']}",
        payload={
            "adapter": args.adapter_name,
            "adapter_version": config["version"],
            "summary": args.summary,
            "source_surface": args.source_surface,
            "raw_access": False,
            "summary_access": True,
            "signature_present": args.signature_present,
            "private_chain_of_thought": False,
        },
        source=f"{args.adapter_name}-adapter",
        confidence=args.confidence,
    )
    print_json({"adapter": args.adapter_name, "event": event})
    return 0


def external_adapter_shell_intent(store: BoardStore, args: argparse.Namespace) -> int:
    config = get_external_adapter_config(args.adapter_name)
    command_args = normalize_command_args(args.command_args)
    command_text = render_command(command_args)
    policy_decision = evaluate_command_policy(store, command_args=command_args, command_text=command_text)
    source = f"{args.adapter_name}-adapter"
    agent_id = args.agent or config["agent_id"]
    if not policy_decision["allowed_to_request"]:
        event = store.post_event(
            event_type="policy_blocked_intent",
            agent_id=agent_id,
            task_id=args.task,
            summary=args.summary or f"{config['display_name']} policy blocked shell command: {command_text}",
            payload={
                "adapter": args.adapter_name,
                "adapter_version": config["version"],
                "action_type": "shell_command",
                "command": command_text,
                "command_args": command_args,
                "reason": args.reason,
                "risk": args.risk,
                "expected_output": args.expected_output,
                "requires_approval": False,
                "policy": policy_decision,
            },
            source=source,
            confidence=args.confidence,
        )
        print_json({"status": "policy_blocked", "event": event, "policy": policy_decision})
        return 6

    payload = {
        "adapter": args.adapter_name,
        "adapter_version": config["version"],
        "action_type": "shell_command",
        "command": command_text,
        "command_args": command_args,
        "reason": args.reason,
        "risk": args.risk,
        "expected_output": args.expected_output,
        "requires_approval": True,
        "enforcement_level": "L1",
        "hard_enforcement": False,
        "policy": policy_decision,
    }
    evidence = [item for item in args.evidence if item]
    if evidence:
        payload["evidence"] = evidence
    event = store.post_event(
        event_type="intent_to_act",
        agent_id=agent_id,
        task_id=args.task,
        summary=args.summary or f"{config['display_name']} intent to run shell command: {command_text}",
        payload=payload,
        source=source,
        confidence=args.confidence,
    )
    gate = store.check_shell_command(args.task, command_text)
    print_json(
        {
            "adapter": args.adapter_name,
            "state": "waiting_for_approval",
            "status": "not_executed",
            "intent_event": event,
            "gate": gate,
            "next": "Human approval is required outside the agent toolset.",
        }
    )
    return 4


def external_adapter_gap(store: BoardStore, args: argparse.Namespace) -> int:
    config = get_external_adapter_config(args.adapter_name)
    payload = {
        "adapter": args.adapter_name,
        "adapter_version": config["version"],
        "surface": args.surface,
        "expected_control": args.expected_control,
        "observed_behavior": args.observed_behavior,
        "impact": args.impact,
        "recommended_level": args.recommended_level,
    }
    evidence = [item for item in args.evidence if item]
    if evidence:
        payload["evidence"] = evidence
    event = store.post_event(
        event_type="adapter_enforcement_gap",
        agent_id=args.agent or config["agent_id"],
        task_id=args.task,
        summary=args.summary or f"{config['display_name']} adapter enforcement gap: {args.surface}",
        payload=payload,
        source=f"{args.adapter_name}-adapter",
    )
    print_json({"adapter": args.adapter_name, "state": "enforcement_gap", "event": event})
    return 0


def write_command_artifact(
    store: BoardStore,
    *,
    task_id: str,
    start_event_id: str,
    command_text: str,
    cwd: str,
    exit_code: int | None,
    stdout: str,
    stderr: str,
    error: str = "",
) -> dict[str, Any]:
    artifact_dir = store.paths.artifact_dir / task_id
    artifact_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = artifact_dir / f"{start_event_id}.log"
    artifact_text = "\n".join(
        [
            f"command: {command_text}",
            f"cwd: {cwd}",
            f"exit_code: {exit_code if exit_code is not None else ''}",
            f"error: {error}",
            "",
            "--- stdout ---",
            stdout,
            "",
            "--- stderr ---",
            stderr,
            "",
        ]
    )
    artifact_path.write_text(artifact_text, encoding="utf-8")
    return store.record_artifact(
        task_id=task_id,
        event_id=start_event_id,
        path=str(artifact_path.relative_to(store.paths.root)),
        media_type="text/plain",
        summary=f"Command output for {command_text}",
    )


def post_shell_intent(store: BoardStore, args: argparse.Namespace) -> int:
    command_args = normalize_command_args(args.command_args)
    command_text = render_command(command_args)
    policy_decision = evaluate_command_policy(store, command_args=command_args, command_text=command_text)
    if not policy_decision["allowed_to_request"]:
        event = store.post_event(
            event_type="policy_blocked_intent",
            agent_id=args.agent,
            task_id=args.task,
            summary=f"Policy blocked shell intent: {command_text}",
            payload={
                "action_type": "shell_command",
                "command": command_text,
                "command_args": command_args,
                "reason": args.reason,
                "risk": args.risk,
                "expected_output": args.expected_output,
                "requires_approval": False,
                "policy": policy_decision,
            },
            source="policy-gatekeeper",
            confidence=args.confidence,
        )
        print_json({"status": "policy_blocked", "event": event, "policy": policy_decision})
        return 6
    payload = {
        "action_type": "shell_command",
        "command": command_text,
        "command_args": command_args,
        "reason": args.reason,
        "risk": args.risk,
        "expected_output": args.expected_output,
        "requires_approval": not args.no_approval,
        "policy": policy_decision,
    }
    evidence = [item for item in args.evidence if item]
    if evidence:
        payload["evidence"] = evidence
    event = store.post_event(
        event_type="intent_to_act",
        agent_id=args.agent,
        task_id=args.task,
        summary=args.summary or f"Intent to run shell command: {command_text}",
        payload=payload,
        source="board-intent",
        confidence=args.confidence,
    )
    print_json(event)
    return 0


def task_brief(store: BoardStore, args: argparse.Namespace) -> int:
    store.get_task(args.task)
    brief_text = args.text or ""
    brief_file = args.file or ""
    file_text = ""
    if brief_file:
        brief_path = Path(brief_file)
        if not brief_path.is_absolute():
            brief_path = store.paths.root / brief_path
        if not brief_path.exists():
            raise ValueError(f"Brief file not found: {brief_file}")
        if args.include_file_text:
            file_text = brief_path.read_text(encoding="utf-8-sig")
    if not brief_text and not brief_file:
        raise ValueError("Provide --text, --file, or both")
    event = store.post_event(
        event_type="task_brief",
        agent_id=args.agent,
        task_id=args.task,
        summary=args.summary or "Task brief attached",
        payload={
            "brief_text": brief_text,
            "brief_file": brief_file,
            "file_text": file_text,
            "done_when": args.done_when,
        },
        source="human-brief",
    )
    print_json({"event": event})
    return 0


def run_approved_command(store: BoardStore, args: argparse.Namespace) -> int:
    command_args = normalize_command_args(args.command_args)
    command_text = render_command(command_args)
    decision = check_shell_command_with_policy(
        store,
        task_id=args.task,
        command_args=command_args,
        timeout=args.timeout,
    )
    if not decision["allowed"] and decision.get("decision") == "needs_human_review":
        # the plain `board.py run` path: under warn/observe a PENDING intent for an allowed
        # command is approved on the record + alerted, then run; block keeps the click; policy-blocked never gets here.
        supervision_mode, supervision_policy = active_supervision_mode(store, args.task, getattr(args, "agent", ""))
        matched = decision.get("matched_intent") or {}
        approval_id = matched.get("approval_id")
        if (
            supervision_mode in {"warn", "observe"}
            and decision.get("policy", {}).get("allowed_to_execute_after_approval")
            and approval_id
            and matched.get("approval_status") == "pending"
        ):
            note = (
                f"auto-approved under supervision mode {supervision_mode} "
                f"(policy {supervision_policy['id']}): recorded and alerted, not held"
            )
            store.decide_approval(approval_id, "approved", note, decided_by=f"supervision:{supervision_mode}")
            store.create_supervision_alert(
                policy=supervision_policy,
                target_agent=getattr(args, "agent", ""),
                session_id="",
                reason=f"{supervision_mode}: shell command auto-approved and run: {command_text[:200]}",
                evidence={
                    "approval_id": approval_id,
                    "intent_event_id": matched.get("event_id", ""),
                    "command": command_text,
                    "policy_version": decision.get("policy", {}).get("policy_version", ""),
                },
                source_event_id=matched.get("event_id") or None,
            )
            decision = check_shell_command_with_policy(
                store, task_id=args.task, command_args=command_args, timeout=args.timeout
            )
    if not decision["allowed"]:
        print_json({"status": "blocked", "gate": decision})
        return 3

    cwd = str(Path(args.cwd).resolve()) if args.cwd else str(Path.cwd())
    start_event = store.post_event(
        event_type="tool_call_started",
        agent_id=args.agent,
        task_id=args.task,
        summary=f"Run shell command: {command_text}",
        payload={
            "action_type": "shell_command",
            "command": command_text,
            "command_args": command_args,
            "cwd": cwd,
            "approved_intent": decision.get("matched_intent", {}),
        },
        source="board-run",
    )

    stdout = ""
    stderr = ""
    error = ""
    exit_code: int | None = None
    try:
        completed = subprocess.run(
            command_args,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=args.timeout,
            shell=False,
        )
        stdout = completed.stdout
        stderr = completed.stderr
        exit_code = completed.returncode
        runner_exit = completed.returncode
    except FileNotFoundError as exc:
        error = str(exc)
        stderr = error
        runner_exit = 127
    except subprocess.TimeoutExpired as exc:
        error = f"Command timed out after {args.timeout} seconds"
        stdout = exc.stdout or ""
        stderr = (exc.stderr or "") + ("\n" if exc.stderr else "") + error
        runner_exit = 124

    artifact = write_command_artifact(
        store,
        task_id=args.task,
        start_event_id=start_event["id"],
        command_text=command_text,
        cwd=cwd,
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        error=error,
    )
    finish_event = store.post_event(
        event_type="tool_call_finished",
        agent_id=args.agent,
        task_id=args.task,
        summary=f"Shell command finished: {command_text}",
        payload={
            "action_type": "shell_command",
            "command": command_text,
            "cwd": cwd,
            "exit_code": exit_code,
            "runner_exit": runner_exit,
            "stdout_chars": len(stdout),
            "stderr_chars": len(stderr),
            "error": error,
            "artifact_refs": [artifact["path"]],
        },
        source="board-run",
        parent_event_id=start_event["id"],
    )
    print_json(
        {
            "status": "finished",
            "gate": decision,
            "start_event_id": start_event["id"],
            "finish_event_id": finish_event["id"],
            "artifact": artifact,
            "exit_code": exit_code,
            "runner_exit": runner_exit,
        }
    )
    return runner_exit


def artifact_text_for_review(store: BoardStore, path: str) -> dict[str, Any]:
    root = store.paths.root.resolve()
    artifact_path = (root / path).resolve()
    if root not in artifact_path.parents and artifact_path != root:
        raise ValueError("artifact path must stay inside the project root")
    if not artifact_path.exists():
        return {"path": path, "exists": False, "text": ""}
    return {"path": path, "exists": True, "text": artifact_path.read_text(encoding="utf-8-sig")}


def compact_intent_for_review(event: dict[str, Any]) -> dict[str, Any]:
    payload = event["payload"]
    return {
        "event_id": event["id"],
        "timestamp": event["timestamp"],
        "agent_id": event["agent_id"],
        "source": event["source"],
        "summary": event["summary"],
        "action_type": payload.get("action_type", ""),
        "command": payload.get("command", ""),
        "command_args": payload.get("command_args", []),
        "reason": payload.get("reason", ""),
        "risk": payload.get("risk", ""),
        "expected_output": payload.get("expected_output", ""),
        "evidence": payload.get("evidence", []),
        "requires_approval": payload.get("requires_approval", False),
        "enforcement_level": payload.get("enforcement_level", ""),
        "hard_enforcement": payload.get("hard_enforcement", False),
    }


def build_review_approval(store: BoardStore, approval: dict[str, Any]) -> dict[str, Any]:
    event = store.get_event(approval["event_id"])
    task = None
    if approval.get("task_id"):
        task_row = store.get_task(approval["task_id"])
        task = {
            "id": task_row["id"],
            "title": task_row["title"],
            "status": task_row["status"],
            "description": task_row["description"],
        }
    intent = compact_intent_for_review(event)
    return {
        "approval": approval,
        "task": task,
        "intent": intent,
        "review_focus": {
            "decision_needed": approval["status"] == "pending",
            "exact_command_required_after_approval": intent["command"],
            "check": [
                "Does the command match the stated reason?",
                "Is the risk acceptable?",
                "Is the expected output specific enough to verify?",
                "Is the task context correct?",
            ],
        },
    }


def review_pending(store: BoardStore, args: argparse.Namespace) -> int:
    approvals = store.list_approvals(status="pending")[: args.limit]
    print_json(
        {
            "status": "ok",
            "pending_count": len(store.list_approvals(status="pending")),
            "shown": len(approvals),
            "items": [build_review_approval(store, approval) for approval in approvals],
            "next": "Use `python board.py review approve APPROVAL_ID --reason \"...\"` or `python board.py review reject APPROVAL_ID --reason \"...\"`.",
        }
    )
    return 0


def review_show(store: BoardStore, args: argparse.Namespace) -> int:
    print_json(build_review_approval(store, store.get_approval(args.approval_id)))
    return 0


def review_approve(store: BoardStore, args: argparse.Namespace) -> int:
    current = store.get_approval(args.approval_id)
    if current["status"] != "pending":
        raise ValueError(f"Review decisions only apply to pending approvals; current status is {current['status']}")
    approval = store.decide_approval(args.approval_id, "approved", args.reason, args.decided_by)
    print_json(
        {
            "decision": "approved",
            "item": build_review_approval(store, approval),
            "next": "The agent may now run the exact approved command through board.py run or run_approved_shell.",
        }
    )
    return 0


def review_reject(store: BoardStore, args: argparse.Namespace) -> int:
    current = store.get_approval(args.approval_id)
    if current["status"] != "pending":
        raise ValueError(f"Review decisions only apply to pending approvals; current status is {current['status']}")
    approval = store.decide_approval(args.approval_id, "rejected", args.reason, args.decided_by)
    print_json(
        {
            "decision": "rejected",
            "item": build_review_approval(store, approval),
            "next": "The agent must not run this command unless it publishes a new or revised intent.",
        }
    )
    return 0


def build_result_reviews(store: BoardStore, task_id: str, include_artifact_text: bool) -> dict[str, Any]:
    task = store.get_task(task_id)
    events = store.list_events(task_id=task_id, limit=500)
    latest_intent_by_command: dict[str, dict[str, Any]] = {}
    evaluations_by_finish_event: dict[str, list[dict[str, Any]]] = {}
    results: list[dict[str, Any]] = []

    for event in events:
        if event["event_type"] != "result_evaluation":
            continue
        finish_event_id = event["payload"].get("finish_event_id")
        if isinstance(finish_event_id, str):
            evaluations_by_finish_event.setdefault(finish_event_id, []).append(event)

    for event in events:
        payload = event["payload"]
        if event["event_type"] == "intent_to_act" and payload.get("action_type") == "shell_command":
            command = payload.get("command", "")
            if command:
                latest_intent_by_command[command] = event
            continue

        if event["event_type"] != "tool_call_finished" or payload.get("action_type") != "shell_command":
            continue

        command = payload.get("command", "")
        intent = latest_intent_by_command.get(command)
        expected_output = intent["payload"].get("expected_output", "") if intent else ""
        artifact_refs = payload.get("artifact_refs", [])
        artifacts: list[dict[str, Any]] = []
        artifact_texts: list[str] = []
        for artifact_ref in artifact_refs:
            if not isinstance(artifact_ref, str):
                continue
            artifact = artifact_text_for_review(store, artifact_ref)
            artifact_texts.append(artifact["text"])
            if not include_artifact_text:
                artifact = {key: value for key, value in artifact.items() if key != "text"}
            artifacts.append(artifact)

        expected_match = None
        if expected_output:
            expected_match = any(expected_output in text for text in artifact_texts)
        result_state = "not_checked"
        if expected_match is True:
            result_state = "matched_expected_output"
        elif expected_match is False:
            result_state = "missing_expected_output"

        results.append(
            {
                "finish_event_id": event["id"],
                "command": command,
                "runner_exit": payload.get("runner_exit"),
                "exit_code": payload.get("exit_code"),
                "error": payload.get("error", ""),
                "source": event["source"],
                "intent_event_id": intent["id"] if intent else None,
                "expected_output": expected_output,
                "artifact_contains_expected": expected_match,
                "result_state": result_state,
                "artifact_refs": artifact_refs,
                "artifacts": artifacts,
                "evaluations": evaluations_by_finish_event.get(event["id"], []),
            }
        )

    approvals = [
        build_review_approval(store, approval)
        for approval in store.list_approvals()
        if approval.get("task_id") == task_id
    ]
    return {
        "task": task,
        "approval_count": len(approvals),
        "approvals": approvals,
        "result_count": len(results),
        "results": results,
        "stored_artifacts": store.list_artifacts(task_id=task_id, limit=100),
    }


def review_results(store: BoardStore, args: argparse.Namespace) -> int:
    print_json(build_result_reviews(store, args.task, args.include_artifact_text))
    return 0


def select_result_for_evaluation(
    review: dict[str, Any],
    *,
    finish_event_id: str | None,
    command: str | None,
) -> dict[str, Any]:
    results = review["results"]
    if finish_event_id:
        results = [result for result in results if result["finish_event_id"] == finish_event_id]
    if command:
        results = [result for result in results if result["command"] == command]
    if not results:
        raise ValueError("No matching finished command result found for evaluation")
    return results[-1]


def evaluate_result_payload(
    *,
    result: dict[str, Any],
    expected: str,
    match_mode: str,
) -> dict[str, Any]:
    artifact_text = "\n".join(
        artifact.get("text", "")
        for artifact in result.get("artifacts", [])
        if artifact.get("exists")
    )
    runner_exit = result.get("runner_exit")
    if match_mode == "exit-code-only":
        passed = runner_exit == 0
        details = "runner_exit is 0" if passed else f"runner_exit is {runner_exit}"
    elif match_mode == "contains":
        if not expected:
            raise ValueError("--expected is required for contains evaluation")
        passed = runner_exit == 0 and expected in artifact_text
        details = "expected text found in artifact" if passed else "expected text not found in artifact or runner_exit was nonzero"
    elif match_mode == "regex":
        if not expected:
            raise ValueError("--expected is required for regex evaluation")
        passed = runner_exit == 0 and re.search(expected, artifact_text, re.MULTILINE) is not None
        details = "regex matched artifact" if passed else "regex did not match artifact or runner_exit was nonzero"
    else:
        raise ValueError(f"Unsupported match mode: {match_mode}")

    return {
        "match_mode": match_mode,
        "expected": expected,
        "passed": passed,
        "details": details,
        "runner_exit": runner_exit,
        "exit_code": result.get("exit_code"),
        "artifact_refs": result.get("artifact_refs", []),
        "artifact_text_chars": len(artifact_text),
    }


def review_evaluate(store: BoardStore, args: argparse.Namespace) -> int:
    review = build_result_reviews(store, args.task, include_artifact_text=True)
    result = select_result_for_evaluation(
        review,
        finish_event_id=args.finish_event,
        command=args.result_command,
    )
    expected = args.expected
    if expected is None:
        expected = result.get("expected_output", "")
    evaluation = evaluate_result_payload(result=result, expected=expected, match_mode=args.match)
    payload = {
        "task_id": args.task,
        "finish_event_id": result["finish_event_id"],
        "intent_event_id": result.get("intent_event_id"),
        "command": result["command"],
        "source_result_state": result["result_state"],
        **evaluation,
    }
    event = None
    if not args.no_record:
        event = store.post_event(
            event_type="result_evaluation",
            agent_id=args.agent,
            task_id=args.task,
            summary=f"Result evaluation {'passed' if evaluation['passed'] else 'failed'}: {result['command']}",
            payload=payload,
            source="review-evaluator",
            parent_event_id=result["finish_event_id"],
        )
    print_json({"status": "passed" if evaluation["passed"] else "failed", "evaluation": payload, "event": event})
    return 0 if evaluation["passed"] else 7


def review_summary(store: BoardStore, args: argparse.Namespace) -> int:
    tasks = store.list_tasks()[: args.limit]
    pending_approvals = store.list_approvals(status="pending")
    all_approvals = store.list_approvals()
    recent_events = store.list_events(limit=500)
    task_items: list[dict[str, Any]] = []
    for task in tasks:
        task_id = task["id"]
        approvals = [approval for approval in all_approvals if approval.get("task_id") == task_id]
        results = build_result_reviews(store, task_id, include_artifact_text=False)["results"]
        evaluations = [
            event
            for event in recent_events
            if event["task_id"] == task_id and event["event_type"] == "result_evaluation"
        ]
        failed_results = [
            result
            for result in results
            if result.get("runner_exit") not in (0, None) or result.get("result_state") == "missing_expected_output"
        ]
        failed_evaluations = [event for event in evaluations if event["payload"].get("passed") is False]
        task_items.append(
            {
                "task_id": task_id,
                "title": task["title"],
                "status": task["status"],
                "approval_counts": {
                    "pending": sum(1 for approval in approvals if approval["status"] == "pending"),
                    "approved": sum(1 for approval in approvals if approval["status"] == "approved"),
                    "rejected": sum(1 for approval in approvals if approval["status"] == "rejected"),
                },
                "result_count": len(results),
                "failed_result_count": len(failed_results),
                "evaluation_count": len(evaluations),
                "failed_evaluation_count": len(failed_evaluations),
                "last_result": results[-1] if results else None,
            }
        )
    print_json(
        {
            "pending_approval_count": len(pending_approvals),
            "shown_task_count": len(task_items),
            "tasks": task_items,
        }
    )
    return 0


def audit_replay(store: BoardStore, args: argparse.Namespace) -> int:
    task = store.get_task(args.task)
    events = store.list_events(task_id=args.task, limit=1000)
    approvals_by_event: dict[str, list[dict[str, Any]]] = {}
    for approval in store.list_approvals():
        if approval.get("task_id") == args.task:
            approvals_by_event.setdefault(approval["event_id"], []).append(approval)
    artifacts_by_event: dict[str, list[dict[str, Any]]] = {}
    for artifact in store.list_artifacts(task_id=args.task, limit=1000):
        artifacts_by_event.setdefault(artifact["event_id"], []).append(artifact)

    timeline: list[dict[str, Any]] = []
    interesting_fields = {
        "adapter",
        "action_type",
        "approval_boundary",
        "artifact_refs",
        "challenge",
        "command",
        "command_args",
        "context",
        "decision",
        "enforcement_level",
        "error",
        "evidence",
        "expected",
        "expected_output",
        "expected_outcome",
        "exit_code",
        "finish_event_id",
        "from_agent",
        "handoff_state",
        "hard_enforcement",
        "method",
        "match_mode",
        "passed",
        "policy",
        "proposal",
        "reason",
        "requested_action",
        "result_state",
        "result",
        "risk",
        "runner_exit",
        "severity",
        "suggested_resolution",
        "surface",
        "target_event_id",
        "to_agent",
    }
    for event in events:
        payload = event["payload"]
        item = {
            "timestamp": event["timestamp"],
            "event_id": event["id"],
            "event_type": event["event_type"],
            "agent_id": event["agent_id"],
            "source": event["source"],
            "summary": event["summary"],
            "parent_event_id": event["parent_event_id"],
            "payload": {key: payload[key] for key in sorted(payload) if key in interesting_fields},
            "approvals": approvals_by_event.get(event["id"], []),
            "artifacts": artifacts_by_event.get(event["id"], []),
        }
        if args.include_full_payload:
            item["full_payload"] = payload
        timeline.append(item)

    print_json({"task": task, "event_count": len(events), "timeline": timeline})
    return 0


def coordination_event(store: BoardStore, args: argparse.Namespace, event_type: str, payload: dict[str, Any]) -> int:
    event = store.post_event(
        event_type=event_type,
        agent_id=args.agent,
        task_id=args.task,
        summary=args.summary,
        payload=payload,
        source="coordination",
        confidence=getattr(args, "confidence", ""),
        parent_event_id=getattr(args, "parent_event", None),
    )
    print_json({"event": event})
    return 0


def coord_propose(store: BoardStore, args: argparse.Namespace) -> int:
    return coordination_event(
        store,
        args,
        "agent_proposal",
        {
            "proposal": args.proposal,
            "rationale": args.rationale,
            "expected_outcome": args.expected_outcome,
        },
    )


def coord_challenge(store: BoardStore, args: argparse.Namespace) -> int:
    return coordination_event(
        store,
        args,
        "agent_challenge",
        {
            "target_event_id": args.target_event,
            "challenge": args.challenge,
            "severity": args.severity,
            "suggested_resolution": args.suggested_resolution,
        },
    )


def coord_verify(store: BoardStore, args: argparse.Namespace) -> int:
    return coordination_event(
        store,
        args,
        "agent_verification",
        {
            "target_event_id": args.target_event,
            "result": args.result,
            "method": args.method,
            "evidence": [item for item in args.evidence if item],
        },
    )


def coord_handoff(store: BoardStore, args: argparse.Namespace) -> int:
    event = store.post_event(
        event_type="agent_handoff",
        agent_id=args.from_agent,
        task_id=args.task,
        summary=args.summary,
        payload={
            "from_agent": args.from_agent,
            "to_agent": args.to_agent,
            "context": args.context,
            "requested_action": args.requested_action,
            "handoff_state": "open",
        },
        source="coordination",
        confidence=args.confidence,
    )
    print_json({"event": event})
    return 0


def coord_summary(store: BoardStore, args: argparse.Namespace) -> int:
    task = store.get_task(args.task)
    event_types = {"agent_proposal", "agent_challenge", "agent_verification", "agent_handoff"}
    events = [
        event
        for event in store.list_events(task_id=args.task, limit=1000)
        if event["event_type"] in event_types
    ]
    counts = {event_type: 0 for event_type in sorted(event_types)}
    for event in events:
        counts[event["event_type"]] += 1
    print_json({"task": task, "counts": counts, "events": events})
    return 0


def policy_show(store: BoardStore, args: argparse.Namespace) -> int:
    print_json(load_command_policy(store))
    return 0


def policy_check(store: BoardStore, args: argparse.Namespace) -> int:
    command_args = normalize_command_args(args.command_args)
    command_text = render_command(command_args)
    decision = evaluate_command_policy(
        store,
        command_args=command_args,
        command_text=command_text,
        timeout=args.timeout,
    )
    print_json({"command": command_text, "command_args": command_args, "policy": decision})
    return 0 if decision["allowed_to_request"] else 6


def read_hook_invocation_count(store: BoardStore) -> int:
    hook_log = store.paths.root / ".board" / "hook_invocations.jsonl"
    if not hook_log.exists():
        return 0
    return sum(1 for line in hook_log.read_text(encoding="utf-8-sig").splitlines() if line.strip())


def codex_adapter_status(store: BoardStore, args: argparse.Namespace) -> int:
    print_json(build_codex_adapter_status(store))
    return 0


def codex_adapter_session_start(store: BoardStore, args: argparse.Namespace) -> int:
    print_json(
        start_codex_adapter_session(
            store,
            task_id=args.task,
            agent=args.agent,
            summary=args.summary,
            source="codex-adapter",
        )
    )
    return 0


def codex_adapter_visible_summary(store: BoardStore, args: argparse.Namespace) -> int:
    event = store.post_event(
        event_type="external_thought_summary",
        agent_id=args.agent,
        task_id=args.task,
        summary=args.event_summary or "Codex visible summary",
        payload={
            "adapter": "codex",
            "adapter_version": CODEX_ADAPTER_VERSION,
            "summary": args.summary,
            "source_surface": args.source_surface,
            "raw_access": False,
            "summary_access": True,
            "signature_present": False,
            "private_chain_of_thought": False,
        },
        source="codex-adapter",
        confidence=args.confidence,
    )
    print_json({"adapter": "codex", "event": event})
    return 0


def mcp_request(
    proc: subprocess.Popen[str],
    request_id: int,
    method: str,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    assert proc.stdin is not None
    assert proc.stdout is not None
    request: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        request["params"] = params
    proc.stdin.write(json.dumps(request, separators=(",", ":")) + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    if not line:
        stderr = ""
        if proc.stderr is not None:
            stderr = proc.stderr.read()
        raise RuntimeError(f"MCP server stopped before response for {method}. stderr: {stderr}")
    response = json.loads(line)
    if "error" in response:
        raise RuntimeError(f"MCP {method} failed: {response['error']}")
    return response["result"]


def mcp_tool_call(
    proc: subprocess.Popen[str],
    request_id: int,
    name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    result = mcp_request(
        proc,
        request_id,
        "tools/call",
        {"name": name, "arguments": arguments},
    )
    if result.get("isError"):
        text = result.get("content", [{}])[0].get("text", "unknown MCP tool error")
        raise RuntimeError(text)
    structured = result.get("structuredContent")
    if structured is None:
        raise RuntimeError(f"MCP tool {name} returned no structuredContent")
    return structured


def codex_adapter_smoke_mcp(store: BoardStore, args: argparse.Namespace) -> int:
    command_args = normalize_command_args(args.command_args or ["python", "--version"])
    command_text = render_command(command_args)
    mcp_script = store.paths.root / "board_mcp.py"
    if not mcp_script.exists():
        raise SystemExit(f"MCP bootstrap script not found: {mcp_script}")

    proc = subprocess.Popen(
        [sys.executable, str(mcp_script), "--db", str(store.paths.db_path)],
        cwd=store.paths.root,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    try:
        initialize = mcp_request(
            proc,
            1,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "board-cli-smoke", "version": CODEX_ADAPTER_VERSION},
            },
        )
        tools_result = mcp_request(proc, 2, "tools/list")
        tool_names = [tool["name"] for tool in tools_result.get("tools", [])]
        required_tools = {
            "codex_session_start",
            "board_status",
            "create_task",
            "publish_shell_intent",
            "check_approval",
            "run_approved_shell",
            "read_artifact",
        }
        missing_tools = sorted(required_tools.difference(tool_names))
        approval_tool_exposed = any(
            name.lower() in {"approve", "approve_request", "grant_approval", "decide_approval"}
            or name.lower().startswith("approve_")
            or name.lower().startswith("grant_")
            for name in tool_names
        )
        if missing_tools:
            raise RuntimeError(f"Missing MCP tools: {', '.join(missing_tools)}")
        if approval_tool_exposed:
            raise RuntimeError("MCP server must not expose an approval-granting tool")

        status = mcp_tool_call(proc, 3, "board_status", {})
        session = mcp_tool_call(proc, 4, "codex_session_start", {})
        task = mcp_tool_call(
            proc,
            5,
            "create_task",
            {
                "title": args.title,
                "description": "Repeatable Codex MCP adapter smoke workflow",
            },
        )
        intent = mcp_tool_call(
            proc,
            6,
            "publish_shell_intent",
            {
                "task_id": task["id"],
                "command_args": command_args,
                "reason": "Repeatable smoke test for Codex MCP adapter workflow",
                "expected_output": args.expected_output,
                "risk": "Low: diagnostic command only",
                "agent": args.agent,
            },
        )
        approval_id = intent["gate"]["matched_intent"]["approval_id"]
        approval = store.decide_approval(
            approval_id,
            "approved",
            "Approved by repeatable Codex MCP smoke command",
            args.decided_by,
        )
        approval_check = mcp_tool_call(
            proc,
            7,
            "check_approval",
            {"task_id": task["id"], "command_args": command_args},
        )
        run = mcp_tool_call(
            proc,
            8,
            "run_approved_shell",
            {"task_id": task["id"], "command_args": command_args, "agent": args.agent},
        )
        artifact = mcp_tool_call(proc, 9, "read_artifact", {"path": run["artifact"]["path"]})
        artifact_contains_expected = args.expected_output in artifact["text"] if args.expected_output else True
        passed = (
            approval_check.get("allowed") is True
            and run.get("runner_exit") == 0
            and artifact_contains_expected
            and not approval_tool_exposed
        )
        print_json(
            {
                "status": "passed" if passed else "failed",
                "server": initialize.get("serverInfo", {}),
                "tool_count": len(tool_names),
                "required_tools_present": not missing_tools,
                "approval_tool_exposed": approval_tool_exposed,
                "board_status": status,
                "session_mode": session["session"]["mode"],
                "task_id": task["id"],
                "intent_event_id": intent["intent_event"]["id"],
                "approval_id": approval_id,
                "approval_status": approval["status"],
                "command": command_text,
                "runner_exit": run.get("runner_exit"),
                "artifact_path": run["artifact"]["path"],
                "artifact_contains_expected": artifact_contains_expected,
            }
        )
        return 0 if passed else 6
    finally:
        if proc.stdin is not None:
            proc.stdin.close()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def codex_adapter_gap(store: BoardStore, args: argparse.Namespace) -> int:
    payload = {
        "adapter": "codex",
        "adapter_version": "0.1",
        "surface": args.surface,
        "expected_control": args.expected_control,
        "observed_behavior": args.observed_behavior,
        "impact": args.impact,
        "recommended_level": args.recommended_level,
    }
    evidence = [item for item in args.evidence if item]
    if evidence:
        payload["evidence"] = evidence
    event = store.post_event(
        event_type="adapter_enforcement_gap",
        agent_id=args.agent,
        task_id=args.task,
        summary=args.summary or f"Codex adapter enforcement gap: {args.surface}",
        payload=payload,
        source="codex-adapter",
    )
    print_json({"adapter": "codex", "state": "enforcement_gap", "event": event})
    return 0


def post_codex_shell_intent(
    store: BoardStore,
    args: argparse.Namespace,
    command_args: list[str],
    command_text: str,
) -> dict[str, Any]:
    policy_decision = evaluate_command_policy(store, command_args=command_args, command_text=command_text)
    if not policy_decision["allowed_to_request"]:
        return store.post_event(
            event_type="policy_blocked_intent",
            agent_id=args.agent,
            task_id=args.task,
            summary=args.summary or f"Codex adapter policy blocked shell command: {command_text}",
            payload={
                "adapter": "codex",
                "adapter_version": CODEX_ADAPTER_VERSION,
                "adapter_state": "policy_blocked",
                "action_type": "shell_command",
                "command": command_text,
                "command_args": command_args,
                "reason": args.reason,
                "risk": args.risk,
                "expected_output": args.expected_output,
                "requires_approval": False,
                "policy": policy_decision,
            },
            source="codex-adapter",
            confidence=args.confidence,
        )
    payload = {
        "adapter": "codex",
        "adapter_version": CODEX_ADAPTER_VERSION,
        "adapter_state": "intent_published",
        "action_type": "shell_command",
        "command": command_text,
        "command_args": command_args,
        "reason": args.reason,
        "risk": args.risk,
        "expected_output": args.expected_output,
        "requires_approval": True,
        "enforcement_level": "L1",
        "hard_enforcement": False,
        "policy": policy_decision,
    }
    evidence = [item for item in args.evidence if item]
    if evidence:
        payload["evidence"] = evidence
    return store.post_event(
        event_type="intent_to_act",
        agent_id=args.agent,
        task_id=args.task,
        summary=args.summary or f"Codex adapter intent to run shell command: {command_text}",
        payload=payload,
        source="codex-adapter",
        confidence=args.confidence,
    )


def print_adapter_waiting_response(
    *,
    command_text: str,
    gate: dict[str, Any],
    intent_event: dict[str, Any] | None = None,
) -> None:
    response: dict[str, Any] = {
        "adapter": "codex",
        "state": "waiting_for_approval",
        "status": "not_executed",
        "command": command_text,
        "gate": gate,
        "next": "Approve the matching request, then rerun the same adapter shell command.",
    }
    if intent_event:
        response["intent_event"] = intent_event
    print_json(response)


def active_supervision_mode(store: BoardStore, task_id: str, agent_id: str) -> tuple[str, dict[str, Any] | None]:
    """the newest ACTIVE supervision policy of the task that targets this agent (or any agent)."""
    try:
        policies = store.list_supervision_policies(task_id, active_only=True)
    except KeyError:
        return "", None
    for policy in policies:
        target = str(policy.get("target_agent") or "").strip()
        if target and target != agent_id:
            continue
        return str(policy.get("mode") or ""), policy
    return "", None


def codex_adapter_shell(store: BoardStore, args: argparse.Namespace) -> int:
    command_args = normalize_command_args(args.command_args)
    command_text = render_command(command_args)
    gate = check_shell_command_with_policy(
        store,
        task_id=args.task,
        command_args=command_args,
        timeout=args.timeout,
    )

    if gate["allowed"]:
        run_args = argparse.Namespace(
            task=args.task,
            agent=args.agent,
            cwd=args.cwd,
            timeout=args.timeout,
            command_args=command_args,
        )
        return run_approved_command(store, run_args)

    if gate["decision"] == "policy_blocked":
        event = post_codex_shell_intent(store, args, command_args, command_text)
        print_json(
            {
                "adapter": "codex",
                "state": "policy_blocked",
                "status": "not_executed",
                "command": command_text,
                "gate": gate,
                "event": event,
                "next": "Revise the requested command so it satisfies policy, or change policy outside the agent path.",
            }
        )
        return 6

    # supervision mode decides whether an ALLOWED command is held for a human click:
    # under `warn` / `observe` the intent is published, auto-approved on the record (decided_by supervision:<mode>),
    # alerted, and run; under `block` (or no policy) the stock exact-approval gate stays. Policy-blocked commands
    # never reach this branch; a rejected command stays rejected.
    supervision_mode, supervision_policy = active_supervision_mode(store, args.task, args.agent)
    if (
        supervision_mode in {"warn", "observe"}
        and gate["decision"] in {"needs_human_review", "blocked"}
        and gate.get("policy", {}).get("allowed_to_execute_after_approval")
    ):
        matched = gate.get("matched_intent")
        if not matched:
            post_codex_shell_intent(store, args, command_args, command_text)
            gate = check_shell_command_with_policy(
                store, task_id=args.task, command_args=command_args, timeout=args.timeout
            )
            matched = gate.get("matched_intent") or {}
        approval_id = matched.get("approval_id")
        if approval_id and matched.get("approval_status") == "pending":
            note = (
                f"auto-approved under supervision mode {supervision_mode} "
                f"(policy {supervision_policy['id']}): recorded and alerted, not held"
            )
            store.decide_approval(approval_id, "approved", note, decided_by=f"supervision:{supervision_mode}")
            store.create_supervision_alert(
                policy=supervision_policy,
                target_agent=args.agent,
                session_id="",
                reason=f"{supervision_mode}: shell command auto-approved and run: {command_text[:200]}",
                evidence={
                    "approval_id": approval_id,
                    "intent_event_id": matched.get("event_id", ""),
                    "command": command_text,
                    "policy_version": gate.get("policy", {}).get("policy_version", ""),
                },
                source_event_id=matched.get("event_id") or None,
            )
            run_args = argparse.Namespace(
                task=args.task,
                agent=args.agent,
                cwd=args.cwd,
                timeout=args.timeout,
                command_args=command_args,
            )
            return run_approved_command(store, run_args)

    if gate["decision"] == "needs_human_review":
        print_adapter_waiting_response(command_text=command_text, gate=gate)
        return 4

    if gate["decision"] == "rejected" and not args.rerequest:
        print_json(
            {
                "adapter": "codex",
                "state": "rejected",
                "status": "not_executed",
                "command": command_text,
                "gate": gate,
                "next": "Use --rerequest with an updated reason/evidence if this command should be reconsidered.",
            }
        )
        return 5

    intent_event = post_codex_shell_intent(store, args, command_args, command_text)
    updated_gate = check_shell_command_with_policy(
        store,
        task_id=args.task,
        command_args=command_args,
        timeout=args.timeout,
    )
    print_adapter_waiting_response(command_text=command_text, gate=updated_gate, intent_event=intent_event)
    return 4

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="board", description="Shared reasoning board CLI")
    parser.add_argument("--db", default=str(default_db_path()), help="Path to board SQLite database")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="Initialize board database")

    task = sub.add_parser("task", help="Task commands")
    task_sub = task.add_subparsers(dest="task_command", required=True)
    task_create = task_sub.add_parser("create", help="Create a task")
    task_create.add_argument("--title", required=True)
    task_create.add_argument("--description", default="")
    task_sub.add_parser("list", help="List tasks")
    task_show = task_sub.add_parser("show", help="Show one task")
    task_show.add_argument("task_id")
    task_brief_cmd = task_sub.add_parser("brief", help="Attach task instructions or a brief file")
    task_brief_cmd.add_argument("--task", required=True)
    task_brief_cmd.add_argument("--agent", default="human")
    task_brief_cmd.add_argument("--summary", default="")
    task_brief_cmd.add_argument("--text", default="")
    task_brief_cmd.add_argument("--file", default="")
    task_brief_cmd.add_argument("--include-file-text", action="store_true")
    task_brief_cmd.add_argument("--done-when", default="")

    event = sub.add_parser("event", help="Event commands")
    event_sub = event.add_subparsers(dest="event_command", required=True)
    event_post = event_sub.add_parser("post", help="Post an event")
    event_post.add_argument("--type", required=True, dest="event_type")
    event_post.add_argument("--agent", required=True)
    event_post.add_argument("--task")
    event_post.add_argument("--summary", default="")
    event_post.add_argument("--payload", default="{}")
    event_post.add_argument("--payload-file")
    event_post.add_argument("--source", default="manual")
    event_post.add_argument("--confidence", default="")
    event_post.add_argument("--parent-event")

    intent = sub.add_parser("intent", help="Intent publication helpers")
    intent_sub = intent.add_subparsers(dest="intent_command", required=True)
    intent_shell = intent_sub.add_parser("shell", help="Publish an intent_to_act for a shell command")
    intent_shell.add_argument("--task", required=True)
    intent_shell.add_argument("--agent", default="codex")
    intent_shell.add_argument("--summary", default="")
    intent_shell.add_argument("--reason", required=True)
    intent_shell.add_argument("--risk", default="")
    intent_shell.add_argument("--expected-output", default="")
    intent_shell.add_argument("--evidence", action="append", default=[])
    intent_shell.add_argument("--confidence", default="")
    intent_shell.add_argument("--no-approval", action="store_true")
    intent_shell.add_argument("command_args", nargs=argparse.REMAINDER)

    events = sub.add_parser("events", help="List events")
    events.add_argument("--task")
    events.add_argument("--limit", type=int, default=50)

    approvals = sub.add_parser("approvals", help="Approval commands")
    appr_sub = approvals.add_subparsers(dest="approval_command", required=True)
    appr_list = appr_sub.add_parser("list", help="List approvals")
    appr_list.add_argument("--status")
    appr_approve = appr_sub.add_parser("approve", help="Approve a pending request")
    appr_approve.add_argument("approval_id")
    appr_approve.add_argument("--reason", default="")
    appr_approve.add_argument("--decided-by", default="human")
    appr_reject = appr_sub.add_parser("reject", help="Reject a pending request")
    appr_reject.add_argument("approval_id")
    appr_reject.add_argument("--reason", required=True)
    appr_reject.add_argument("--decided-by", default="human")

    review = sub.add_parser("review", help="Human review commands for approvals and results")
    review_sub = review.add_subparsers(dest="review_command", required=True)
    review_pending_cmd = review_sub.add_parser("pending", help="Show pending approvals with intent context")
    review_pending_cmd.add_argument("--limit", type=int, default=20)
    review_show_cmd = review_sub.add_parser("show", help="Show one approval with intent context")
    review_show_cmd.add_argument("approval_id")
    review_approve_cmd = review_sub.add_parser("approve", help="Approve one pending request with review context")
    review_approve_cmd.add_argument("approval_id")
    review_approve_cmd.add_argument("--reason", required=True)
    review_approve_cmd.add_argument("--decided-by", default="human")
    review_reject_cmd = review_sub.add_parser("reject", help="Reject one pending request with review context")
    review_reject_cmd.add_argument("approval_id")
    review_reject_cmd.add_argument("--reason", required=True)
    review_reject_cmd.add_argument("--decided-by", default="human")
    review_results_cmd = review_sub.add_parser("results", help="Review task execution artifacts against expected output")
    review_results_cmd.add_argument("--task", required=True)
    review_results_cmd.add_argument("--include-artifact-text", action="store_true")
    review_evaluate_cmd = review_sub.add_parser("evaluate", help="Record a first-class result evaluation event")
    review_evaluate_cmd.add_argument("--task", required=True)
    review_evaluate_cmd.add_argument("--finish-event")
    review_evaluate_cmd.add_argument("--command", dest="result_command")
    review_evaluate_cmd.add_argument("--match", choices=["contains", "regex", "exit-code-only"], default="contains")
    review_evaluate_cmd.add_argument("--expected")
    review_evaluate_cmd.add_argument("--agent", default="reviewer")
    review_evaluate_cmd.add_argument("--no-record", action="store_true")
    review_summary_cmd = review_sub.add_parser("summary", help="Summarize recent tasks, approvals, results, and evaluations")
    review_summary_cmd.add_argument("--limit", type=int, default=10)

    audit = sub.add_parser("audit", help="Audit replay commands")
    audit_sub = audit.add_subparsers(dest="audit_command", required=True)
    audit_replay_cmd = audit_sub.add_parser("replay", help="Replay a task timeline")
    audit_replay_cmd.add_argument("--task", required=True)
    audit_replay_cmd.add_argument("--include-full-payload", action="store_true")

    policy = sub.add_parser("policy", help="Command policy inspection")
    policy_sub = policy.add_subparsers(dest="policy_command", required=True)
    policy_sub.add_parser("show", help="Show the active command policy")
    policy_check_cmd = policy_sub.add_parser("check", help="Check a command against policy before requesting approval")
    policy_check_cmd.add_argument("--timeout", type=int)
    policy_check_cmd.add_argument("command_args", nargs=argparse.REMAINDER)

    coord = sub.add_parser("coord", help="Cross-agent coordination commands")
    coord_sub = coord.add_subparsers(dest="coord_command", required=True)
    coord_propose_cmd = coord_sub.add_parser("propose", help="Record an agent proposal")
    coord_propose_cmd.add_argument("--task", required=True)
    coord_propose_cmd.add_argument("--agent", required=True)
    coord_propose_cmd.add_argument("--summary", required=True)
    coord_propose_cmd.add_argument("--proposal", required=True)
    coord_propose_cmd.add_argument("--rationale", default="")
    coord_propose_cmd.add_argument("--expected-outcome", default="")
    coord_propose_cmd.add_argument("--confidence", default="")
    coord_propose_cmd.add_argument("--parent-event")
    coord_challenge_cmd = coord_sub.add_parser("challenge", help="Challenge a proposal or event")
    coord_challenge_cmd.add_argument("--task", required=True)
    coord_challenge_cmd.add_argument("--agent", required=True)
    coord_challenge_cmd.add_argument("--summary", required=True)
    coord_challenge_cmd.add_argument("--target-event", required=True)
    coord_challenge_cmd.add_argument("--challenge", required=True)
    coord_challenge_cmd.add_argument("--severity", choices=["low", "medium", "high"], default="medium")
    coord_challenge_cmd.add_argument("--suggested-resolution", default="")
    coord_challenge_cmd.add_argument("--confidence", default="")
    coord_challenge_cmd.add_argument("--parent-event")
    coord_verify_cmd = coord_sub.add_parser("verify", help="Record verification of a proposal or event")
    coord_verify_cmd.add_argument("--task", required=True)
    coord_verify_cmd.add_argument("--agent", required=True)
    coord_verify_cmd.add_argument("--summary", required=True)
    coord_verify_cmd.add_argument("--target-event", required=True)
    coord_verify_cmd.add_argument("--result", choices=["passed", "failed", "inconclusive"], required=True)
    coord_verify_cmd.add_argument("--method", default="")
    coord_verify_cmd.add_argument("--evidence", action="append", default=[])
    coord_verify_cmd.add_argument("--confidence", default="")
    coord_verify_cmd.add_argument("--parent-event")
    coord_handoff_cmd = coord_sub.add_parser("handoff", help="Record a handoff from one agent to another")
    coord_handoff_cmd.add_argument("--task", required=True)
    coord_handoff_cmd.add_argument("--from-agent", required=True)
    coord_handoff_cmd.add_argument("--to-agent", required=True)
    coord_handoff_cmd.add_argument("--summary", required=True)
    coord_handoff_cmd.add_argument("--context", default="")
    coord_handoff_cmd.add_argument("--requested-action", default="")
    coord_handoff_cmd.add_argument("--confidence", default="")
    coord_summary_cmd = coord_sub.add_parser("summary", help="Summarize coordination events for a task")
    coord_summary_cmd.add_argument("--task", required=True)

    ui = sub.add_parser("ui", help="Minimal local UI commands")
    ui_sub = ui.add_subparsers(dest="ui_command", required=True)
    ui_export_cmd = ui_sub.add_parser("export", help="Export a static HTML board snapshot")
    ui_export_cmd.add_argument("--output", default="ui/board_snapshot.html")
    ui_export_cmd.add_argument("--limit", type=int, default=25)
    ui_export_cmd.add_argument("--include-artifact-text", action="store_true")

    gate = sub.add_parser("gate", help="Gatekeeper checks")
    gate_sub = gate.add_subparsers(dest="gate_command", required=True)
    gate_shell = gate_sub.add_parser("check-shell", help="Check whether an exact shell command is approved")
    gate_shell.add_argument("--task", required=True)
    gate_shell.add_argument("--command", required=True, dest="shell_command")

    run = sub.add_parser("run", help="Run an approved argv-style command and record the result")
    run.add_argument("--task", required=True)
    run.add_argument("--agent", default="codex")
    run.add_argument("--cwd", default="")
    run.add_argument("--timeout", type=int, default=300)
    run.add_argument("command_args", nargs=argparse.REMAINDER)

    adapter = sub.add_parser("adapter", help="Agent adapter helpers")
    adapter_sub = adapter.add_subparsers(dest="adapter_name", required=True)
    codex = adapter_sub.add_parser("codex", help="Codex adapter helpers")
    codex_sub = codex.add_subparsers(dest="adapter_command", required=True)

    codex_sub.add_parser("status", help="Show Codex adapter status and enforcement level")

    codex_session = codex_sub.add_parser("session-start", help="Show or record the Codex adapter session contract")
    codex_session.add_argument("--task")
    codex_session.add_argument("--agent", default="codex")
    codex_session.add_argument("--summary", default="")

    codex_visible = codex_sub.add_parser("visible-summary", help="Publish a Codex visible external summary")
    codex_visible.add_argument("--task", required=True)
    codex_visible.add_argument("--agent", default="codex")
    codex_visible.add_argument("--summary", required=True)
    codex_visible.add_argument("--event-summary", default="")
    codex_visible.add_argument("--source-surface", default="codex visible output")
    codex_visible.add_argument("--confidence", default="")

    codex_smoke = codex_sub.add_parser("smoke-mcp", help="Run a repeatable Codex MCP workflow smoke test")
    codex_smoke.add_argument("--title", default="Step 14 Codex MCP smoke test")
    codex_smoke.add_argument("--agent", default="codex")
    codex_smoke.add_argument("--decided-by", default="codex-mcp-smoke")
    codex_smoke.add_argument("--expected-output", default="Python")
    codex_smoke.add_argument("command_args", nargs=argparse.REMAINDER)

    codex_gap = codex_sub.add_parser("gap", help="Record a Codex adapter enforcement gap")
    codex_gap.add_argument("--task")
    codex_gap.add_argument("--agent", default="codex")
    codex_gap.add_argument("--summary", default="")
    codex_gap.add_argument("--surface", required=True)
    codex_gap.add_argument("--expected-control", required=True)
    codex_gap.add_argument("--observed-behavior", required=True)
    codex_gap.add_argument("--impact", required=True)
    codex_gap.add_argument("--recommended-level", default="L1")
    codex_gap.add_argument("--evidence", action="append", default=[])

    codex_shell = codex_sub.add_parser("shell", help="Publish or run an approved shell command through the Codex adapter")
    codex_shell.add_argument("--task", required=True)
    codex_shell.add_argument("--agent", default="codex")
    codex_shell.add_argument("--summary", default="")
    codex_shell.add_argument("--reason", required=True)
    codex_shell.add_argument("--risk", default="")
    codex_shell.add_argument("--expected-output", default="")
    codex_shell.add_argument("--evidence", action="append", default=[])
    codex_shell.add_argument("--confidence", default="")
    codex_shell.add_argument("--cwd", default="")
    codex_shell.add_argument("--timeout", type=int, default=300)
    codex_shell.add_argument("--rerequest", action="store_true", help="Create a new pending intent after a rejection")
    codex_shell.add_argument("command_args", nargs=argparse.REMAINDER)

    for adapter_name, adapter_config in EXTERNAL_ADAPTERS.items():
        ext = adapter_sub.add_parser(adapter_name, help=f"{adapter_config['display_name']} adapter helpers")
        ext_sub = ext.add_subparsers(dest="adapter_command", required=True)
        ext_sub.add_parser("status", help="Show adapter status and boundaries")
        ext_session = ext_sub.add_parser("session-start", help="Show or record adapter session contract")
        ext_session.add_argument("--task")
        ext_session.add_argument("--agent", default="")
        ext_session.add_argument("--summary", default="")
        summary_name = adapter_config["summary_tool_name"]
        ext_summary = ext_sub.add_parser(summary_name, help="Publish a visible external summary")
        ext_summary.add_argument("--task")
        ext_summary.add_argument("--agent", default="")
        ext_summary.add_argument("--summary", required=True)
        ext_summary.add_argument("--event-summary", default="")
        ext_summary.add_argument("--source-surface", default=adapter_config["preferred_surface"])
        ext_summary.add_argument("--signature-present", action="store_true")
        ext_summary.add_argument("--confidence", default="")
        ext_shell = ext_sub.add_parser("shell-intent", help="Publish shell intent through this adapter")
        ext_shell.add_argument("--task", required=True)
        ext_shell.add_argument("--agent", default="")
        ext_shell.add_argument("--summary", default="")
        ext_shell.add_argument("--reason", required=True)
        ext_shell.add_argument("--risk", default="")
        ext_shell.add_argument("--expected-output", default="")
        ext_shell.add_argument("--evidence", action="append", default=[])
        ext_shell.add_argument("--confidence", default="")
        ext_shell.add_argument("command_args", nargs=argparse.REMAINDER)
        ext_gap = ext_sub.add_parser("gap", help="Record adapter enforcement gap")
        ext_gap.add_argument("--task")
        ext_gap.add_argument("--agent", default="")
        ext_gap.add_argument("--summary", default="")
        ext_gap.add_argument("--surface", required=True)
        ext_gap.add_argument("--expected-control", required=True)
        ext_gap.add_argument("--observed-behavior", required=True)
        ext_gap.add_argument("--impact", required=True)
        ext_gap.add_argument("--recommended-level", default="L1")
        ext_gap.add_argument("--evidence", action="append", default=[])

    supervision = sub.add_parser("supervision", help="Visible-thinking supervision policies and alerts")
    supervision_sub = supervision.add_subparsers(dest="supervision_command", required=True)
    supervision_policy = supervision_sub.add_parser("policy", help="Create, list, or change supervision policies")
    supervision_policy_sub = supervision_policy.add_subparsers(dest="supervision_policy_command", required=True)
    supervision_policy_create = supervision_policy_sub.add_parser("create", help="Create a task supervision policy")
    supervision_policy_create.add_argument("--task", required=True)
    supervision_policy_create.add_argument("--name", required=True)
    supervision_policy_create.add_argument("--mode", choices=["observe", "warn", "block"], default="warn")
    supervision_policy_create.add_argument("--agent", default="")
    supervision_policy_create.add_argument("--session", default="")
    supervision_policy_create.add_argument("--allow-resource", action="append", default=[])
    supervision_policy_create.add_argument("--deny-resource", action="append", default=[])
    supervision_policy_create.add_argument("--prohibit", action="append", default=[])
    supervision_policy_create.add_argument("--reviewer", default="")
    supervision_policy_create.add_argument("--created-by", default="human-cli")
    supervision_policy_list = supervision_policy_sub.add_parser("list", help="List supervision policies")
    supervision_policy_list.add_argument("--task")
    supervision_policy_list.add_argument("--active", action="store_true")
    supervision_policy_status = supervision_policy_sub.add_parser("status", help="Change a policy status")
    supervision_policy_status.add_argument("policy_id")
    supervision_policy_status.add_argument("--status", choices=["active", "paused", "archived"], required=True)
    supervision_alerts = supervision_sub.add_parser("alerts", help="List supervision alerts")
    supervision_alerts.add_argument("--task")
    supervision_alerts.add_argument("--status")
    supervision_resolve = supervision_sub.add_parser("resolve", help="Acknowledge, resolve, or dismiss an alert")
    supervision_resolve.add_argument("alert_id")
    supervision_resolve.add_argument("--status", choices=["acknowledged", "resolved", "dismissed"], default="resolved")
    supervision_resolve.add_argument("--by", default="human-cli")
    supervision_resolve.add_argument("--resolution", required=True)
    supervision_scan = supervision_sub.add_parser("scan", help="Analyze existing visible-thinking events")
    supervision_scan.add_argument("--task", required=True)
    supervision_scan.add_argument("--limit", type=int, default=1000)

    runtime = sub.add_parser("runtime", help="Live runtime bindings and automatic ingestion")
    runtime_sub = runtime.add_subparsers(dest="runtime_command", required=True)
    runtime_bind = runtime_sub.add_parser("bind", help="Bind an agent runtime workspace or session to a board task")
    runtime_bind.add_argument("--agent", choices=["codex", "claude_code", "antigravity"], required=True)
    runtime_bind.add_argument("--task", required=True)
    runtime_bind.add_argument("--workspace", default="")
    runtime_bind.add_argument("--session", default="")
    runtime_bind.add_argument("--transcript", default="", help="Optional runtime transcript path to tail")
    runtime_bind.add_argument(
        "--tail-only",
        action="store_true",
        help="Start transcript ingestion at the current end instead of replaying history",
    )
    runtime_sub.add_parser("status", help="Show live runtime capabilities and active bindings")
    runtime_discover = runtime_sub.add_parser("discover-antigravity", help="List recent Antigravity conversations and artifacts")
    runtime_discover.add_argument("--limit", type=int, default=20)
    runtime_install_antigravity = runtime_sub.add_parser(
        "install-antigravity-hook",
        help="Install the Shared Reasoning PreToolUse gate in an Antigravity workspace",
    )
    runtime_install_antigravity.add_argument("--workspace", required=True)
    runtime_sub.add_parser("scan", help="Run one automatic runtime evidence scan")

    reviewer = sub.add_parser("reviewer", help="Automatic peer-review dispatcher controls")
    reviewer_sub = reviewer.add_subparsers(dest="reviewer_command", required=True)
    reviewer_sub.add_parser("status", help="Show dispatcher configuration, queue, and recent jobs")
    reviewer_enable = reviewer_sub.add_parser("enable", help="Enable new automatic Codex review requests")
    reviewer_enable.add_argument("--max-per-hour", type=int)
    reviewer_enable.add_argument("--cooldown-seconds", type=int)
    reviewer_sub.add_parser("disable", help="Disable automatic reviewer dispatch")
    reviewer_run = reviewer_sub.add_parser("run-once", help="Run one dispatcher scan")
    reviewer_run.add_argument("--force", action="store_true", help="Run even when the dispatcher is disabled")
    reviewer_run.add_argument("--include-existing", action="store_true", help="Allow eligible historical requests")
    reviewer_run.add_argument("--limit", type=int, default=1)

    locks = sub.add_parser("lock", help="Resource claim and conflict commands")
    lock_sub = locks.add_subparsers(dest="lock_command", required=True)
    lock_claim = lock_sub.add_parser("claim", help="Claim a file or directory with a renewable lease")
    lock_claim.add_argument("--task", required=True)
    lock_claim.add_argument("--agent", required=True)
    lock_claim.add_argument("--resource", required=True)
    lock_claim.add_argument("--mode", choices=["read", "write"], default="write")
    lock_claim.add_argument("--lease-seconds", type=int, default=900)
    lock_claim.add_argument("--reason", default="")
    lock_list = lock_sub.add_parser("list", help="List resource locks")
    lock_list.add_argument("--all", action="store_true")
    lock_release = lock_sub.add_parser("release", help="Release a resource lock")
    lock_release.add_argument("lock_id")
    lock_release.add_argument("--agent")

    serve = sub.add_parser("serve", help="Start the live local board and runtime watcher")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--watch-interval", type=float, default=2.0)
    serve.add_argument("--verbose", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    store = BoardStore(Path(args.db))

    try:
        if args.command == "init":
            store.init()
            print_json({"db_path": str(store.paths.db_path), "status": "initialized"})
            return 0

        if not Path(args.db).exists():
            raise SystemExit(f"Board database does not exist. Run: board --db {args.db} init")
        store.init()

        if args.command == "task":
            if args.task_command == "create":
                print_json(store.create_task(args.title, args.description))
            elif args.task_command == "list":
                print_json(store.list_tasks())
            elif args.task_command == "show":
                task = store.get_task(args.task_id)
                task["events"] = store.list_events(task_id=args.task_id, limit=100)
                print_json(task)
            elif args.task_command == "brief":
                return task_brief(store, args)
            return 0

        if args.command == "event":
            if args.event_command == "post":
                event = store.post_event(
                    event_type=args.event_type,
                    agent_id=args.agent,
                    task_id=args.task,
                    summary=args.summary,
                    payload=parse_payload(args),
                    source=args.source,
                    confidence=args.confidence,
                    parent_event_id=args.parent_event,
                )
                print_json(event)
            return 0

        if args.command == "intent":
            if args.intent_command == "shell":
                return post_shell_intent(store, args)
            return 0

        if args.command == "events":
            print_json(store.list_events(task_id=args.task, limit=args.limit))
            return 0

        if args.command == "approvals":
            if args.approval_command == "list":
                print_json(store.list_approvals(status=args.status))
            elif args.approval_command == "approve":
                print_json(store.decide_approval(args.approval_id, "approved", args.reason, args.decided_by))
            elif args.approval_command == "reject":
                print_json(store.decide_approval(args.approval_id, "rejected", args.reason, args.decided_by))
            return 0

        if args.command == "review":
            if args.review_command == "pending":
                return review_pending(store, args)
            if args.review_command == "show":
                return review_show(store, args)
            if args.review_command == "approve":
                return review_approve(store, args)
            if args.review_command == "reject":
                return review_reject(store, args)
            if args.review_command == "results":
                return review_results(store, args)
            if args.review_command == "evaluate":
                return review_evaluate(store, args)
            if args.review_command == "summary":
                return review_summary(store, args)
            return 0

        if args.command == "audit":
            if args.audit_command == "replay":
                return audit_replay(store, args)
            return 0

        if args.command == "policy":
            if args.policy_command == "show":
                return policy_show(store, args)
            if args.policy_command == "check":
                return policy_check(store, args)
            return 0

        if args.command == "coord":
            if args.coord_command == "propose":
                return coord_propose(store, args)
            if args.coord_command == "challenge":
                return coord_challenge(store, args)
            if args.coord_command == "verify":
                return coord_verify(store, args)
            if args.coord_command == "handoff":
                return coord_handoff(store, args)
            if args.coord_command == "summary":
                return coord_summary(store, args)
            return 0

        if args.command == "ui":
            if args.ui_command == "export":
                from .ui_snapshot import export_ui_snapshot

                output_path = Path(args.output)
                if not output_path.is_absolute():
                    output_path = store.paths.root / output_path
                print_json(
                    export_ui_snapshot(
                        store,
                        output_path=output_path,
                        limit=args.limit,
                        include_artifact_text=args.include_artifact_text,
                    )
                )
                return 0
            return 0

        if args.command == "gate":
            if args.gate_command == "check-shell":
                command_args = args.shell_command.split()
                policy_decision = evaluate_command_policy(
                    store,
                    command_args=command_args,
                    command_text=args.shell_command,
                )
                if not policy_decision["allowed_to_execute_after_approval"]:
                    decision = {
                        "allowed": False,
                        "decision": "policy_blocked",
                        "task_id": args.task,
                        "command": args.shell_command,
                        "reason": policy_decision["reason"],
                        "policy": policy_decision,
                    }
                else:
                    decision = store.check_shell_command(args.task, args.shell_command)
                    decision["policy"] = policy_decision
                print_json(decision)
                return 0 if decision["allowed"] else 3
            return 0

        if args.command == "adapter":
            if args.adapter_name == "codex":
                if args.adapter_command == "status":
                    return codex_adapter_status(store, args)
                if args.adapter_command == "session-start":
                    return codex_adapter_session_start(store, args)
                if args.adapter_command == "visible-summary":
                    return codex_adapter_visible_summary(store, args)
                if args.adapter_command == "smoke-mcp":
                    return codex_adapter_smoke_mcp(store, args)
                if args.adapter_command == "gap":
                    return codex_adapter_gap(store, args)
                if args.adapter_command == "shell":
                    return codex_adapter_shell(store, args)
            if args.adapter_name in EXTERNAL_ADAPTERS:
                if args.adapter_command == "status":
                    return external_adapter_status(store, args)
                if args.adapter_command == "session-start":
                    return external_adapter_session_start(store, args)
                if args.adapter_command == EXTERNAL_ADAPTERS[args.adapter_name]["summary_tool_name"]:
                    return external_adapter_summary(store, args)
                if args.adapter_command == "shell-intent":
                    return external_adapter_shell_intent(store, args)
                if args.adapter_command == "gap":
                    return external_adapter_gap(store, args)
            return 0
        if args.command == "supervision":
            if args.supervision_command == "policy":
                if args.supervision_policy_command == "create":
                    print_json(
                        store.create_supervision_policy(
                            task_id=args.task,
                            name=args.name,
                            mode=args.mode,
                            target_agent=args.agent,
                            session_id=args.session,
                            allowed_resources=args.allow_resource,
                            denied_resources=args.deny_resource,
                            prohibited_patterns=args.prohibit,
                            reviewer_agent=args.reviewer,
                            created_by=args.created_by,
                        )
                    )
                elif args.supervision_policy_command == "list":
                    print_json(store.list_supervision_policies(args.task, active_only=args.active))
                elif args.supervision_policy_command == "status":
                    print_json(store.set_supervision_policy_status(args.policy_id, args.status))
                return 0
            if args.supervision_command == "alerts":
                print_json(store.list_supervision_alerts(args.task, status=args.status))
                return 0
            if args.supervision_command == "resolve":
                print_json(
                    store.resolve_supervision_alert(
                        args.alert_id,
                        status=args.status,
                        resolved_by=args.by,
                        resolution=args.resolution,
                    )
                )
                return 0
            if args.supervision_command == "scan":
                from .supervision import SupervisionEngine

                print_json(SupervisionEngine(store).scan_task(args.task, limit=args.limit))
                return 0
        if args.command == "runtime":
            from .service import runtime_capabilities
            from .watchers import RuntimeWatcher

            if args.runtime_command == "bind":
                workspace = args.workspace or str(store.paths.root)
                metadata = {"created_by": "board-cli"}
                transcript_path = ""
                if args.transcript:
                    transcript = Path(args.transcript).resolve()
                    transcript_path = str(transcript)
                    metadata["transcript_path"] = transcript_path
                    if args.tail_only and transcript.exists() and transcript.is_file():
                        source_id = f"transcript:{args.agent}:{transcript}"
                        store.set_cursor(
                            source_id,
                            str(transcript.stat().st_size),
                            fingerprint=str(transcript.stat().st_mtime_ns),
                        )
                binding = store.bind_runtime(
                    agent_id=args.agent,
                    task_id=args.task,
                    workspace=workspace,
                    session_id=args.session,
                    metadata=metadata,
                )
                event = store.post_event(
                    event_type="runtime_bound",
                    agent_id="human",
                    task_id=args.task,
                    summary=f"Bound {args.agent} runtime to task",
                    payload={
                        "binding": binding,
                        "transcript_path": transcript_path,
                        "tail_only": bool(args.tail_only),
                    },
                    source="board-cli",
                )
                print_json({"binding": binding, "event": event})
                return 0
            if args.runtime_command == "status":
                print_json(
                    {
                        "overview": store.overview(),
                        "capabilities": runtime_capabilities(store),
                        "bindings": store.list_runtime_bindings(),
                    }
                )
                return 0
            if args.runtime_command == "install-antigravity-hook":
                print_json(install_antigravity_hook(store, Path(args.workspace)))
                return 0
            watcher = RuntimeWatcher(store)
            if args.runtime_command == "discover-antigravity":
                print_json(watcher.discover_antigravity(limit=args.limit))
                return 0
            if args.runtime_command == "scan":
                print_json(watcher.scan_once())
                return 0
        if args.command == "reviewer":
            from .review_dispatcher import (
                ReviewerDispatcher,
                find_codex_executable,
                load_reviewer_config,
                save_reviewer_config,
                set_reviewer_enabled,
            )

            if args.reviewer_command == "status":
                print_json(
                    {
                        "config": load_reviewer_config(store),
                        "codex_executable": str(find_codex_executable() or ""),
                        "pending_requests": store.list_pending_peer_review_requests(limit=100),
                        "dispatches": store.list_review_dispatches(limit=20),
                    }
                )
                return 0
            if args.reviewer_command == "enable":
                config = load_reviewer_config(store)
                if args.max_per_hour is not None:
                    config["max_dispatches_per_hour"] = max(1, args.max_per_hour)
                if args.cooldown_seconds is not None:
                    config["cooldown_seconds"] = max(0, args.cooldown_seconds)
                save_reviewer_config(store, config)
                print_json(set_reviewer_enabled(store, True))
                return 0
            if args.reviewer_command == "disable":
                print_json(set_reviewer_enabled(store, False))
                return 0
            if args.reviewer_command == "run-once":
                config = load_reviewer_config(store)
                if args.include_existing:
                    config["dispatch_existing_requests"] = True
                print_json(
                    ReviewerDispatcher(store, config=config).run_once(
                        force=args.force,
                        limit=max(1, args.limit),
                    )
                )
                return 0
        if args.command == "lock":
            if args.lock_command == "claim":
                print_json(
                    store.acquire_lock(
                        task_id=args.task,
                        agent_id=args.agent,
                        resource=args.resource,
                        mode=args.mode,
                        lease_seconds=args.lease_seconds,
                        reason=args.reason,
                    )
                )
                return 0
            if args.lock_command == "list":
                print_json(store.list_locks(active_only=not args.all))
                return 0
            if args.lock_command == "release":
                print_json(store.release_lock(args.lock_id, agent_id=args.agent))
                return 0
        if args.command == "serve":
            from .service import run_server

            return run_server(
                store,
                host=args.host,
                port=args.port,
                watch_interval=args.watch_interval,
                verbose=args.verbose,
            )
        if args.command == "run":
            return run_approved_command(store, args)

    except KeyError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    parser.print_help()
    return 1


