from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from .cli import (
    build_codex_adapter_status,
    check_shell_command_with_policy,
    evaluate_command_policy,
    render_command,
    start_codex_adapter_session,
    write_command_artifact,
)
from .storage import BoardStore


SERVER_NAME = "shared-reasoning-board"
SERVER_VERSION = "1.0.0"
PROTOCOL_VERSION = "2024-11-05"


def default_db_path() -> Path:
    return Path.cwd() / ".board" / "board.db"


def normalize_string_list(value: Any, field: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{field} must be an array of strings")
    if not value:
        raise ValueError(f"{field} must not be empty")
    return value


def optional_string_list(value: Any, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{field} must be an array of strings")
    return value


def required_string(args: dict[str, Any], field: str) -> str:
    value = args.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} is required")
    return value.strip()


def text_tool_result(value: Any) -> dict[str, Any]:
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(value, indent=2, sort_keys=True),
            }
        ],
        "structuredContent": value,
    }


def error_tool_result(message: str) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": message}],
        "isError": True,
        "structuredContent": {"error": message},
    }


def schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


def tool_definition(name: str, description: str, input_schema: dict[str, Any]) -> dict[str, Any]:
    return {"name": name, "description": description, "inputSchema": input_schema}


TOOLS = [
    tool_definition(
        "codex_session_start",
        "Show the Codex adapter operating contract and optionally record an adapter_session_started event.",
        schema(
            {
                "task_id": {"type": "string"},
                "agent": {"type": "string"},
                "summary": {"type": "string"},
            },
        ),
    ),
    tool_definition(
        "board_status",
        "Show shared reasoning board status, enforcement level, and pending approval count.",
        schema({}),
    ),
    tool_definition(
        "create_task",
        "Create a board task for coordinated work.",
        schema(
            {
                "title": {"type": "string"},
                "description": {"type": "string"},
            },
            ["title"],
        ),
    ),
    tool_definition(
        "list_tasks",
        "List board tasks.",
        schema({}),
    ),
    tool_definition(
        "publish_shell_intent",
        "Publish an intent_to_act event for a shell command. This does not execute the command.",
        schema(
            {
                "task_id": {"type": "string"},
                "command_args": {"type": "array", "items": {"type": "string"}},
                "reason": {"type": "string"},
                "expected_output": {"type": "string"},
                "risk": {"type": "string"},
                "evidence": {"type": "array", "items": {"type": "string"}},
                "agent": {"type": "string"},
                "confidence": {"type": "string"},
            },
            ["task_id", "command_args", "reason"],
        ),
    ),
    tool_definition(
        "check_approval",
        "Check whether an exact shell command has an approved intent for a task.",
        schema(
            {
                "task_id": {"type": "string"},
                "command_args": {"type": "array", "items": {"type": "string"}},
            },
            ["task_id", "command_args"],
        ),
    ),
    tool_definition(
        "run_approved_shell",
        "Run an exact shell command only if a matching board intent is already approved.",
        schema(
            {
                "task_id": {"type": "string"},
                "command_args": {"type": "array", "items": {"type": "string"}},
                "cwd": {"type": "string"},
                "timeout": {"type": "integer"},
                "agent": {"type": "string"},
            },
            ["task_id", "command_args"],
        ),
    ),
    tool_definition(
        "list_events",
        "List board events, optionally scoped to a task.",
        schema(
            {
                "task_id": {"type": "string"},
                "limit": {"type": "integer"},
            },
        ),
    ),
    tool_definition(
        "read_artifact",
        "Read a board artifact by path relative to the project root.",
        schema({"path": {"type": "string"}}, ["path"]),
    ),
    tool_definition(
        "record_enforcement_gap",
        "Record an adapter_enforcement_gap event when an agent surface is not fully controlled.",
        schema(
            {
                "task_id": {"type": "string"},
                "surface": {"type": "string"},
                "expected_control": {"type": "string"},
                "observed_behavior": {"type": "string"},
                "impact": {"type": "string"},
                "recommended_level": {"type": "string"},
                "evidence": {"type": "array", "items": {"type": "string"}},
                "agent": {"type": "string"},
            },
            ["surface", "expected_control", "observed_behavior", "impact"],
        ),
    ),
    tool_definition(
        "publish_external_thought_summary",
        "Publish a visible, external thought summary from an agent UI/API. This is not private chain-of-thought.",
        schema(
            {
                "task_id": {"type": "string"},
                "summary": {"type": "string"},
                "source_surface": {"type": "string"},
                "raw_access": {"type": "boolean"},
                "summary_access": {"type": "boolean"},
                "signature_present": {"type": "boolean"},
                "agent": {"type": "string"},
                "confidence": {"type": "string"},
            },
            ["summary", "source_surface"],
        ),
    ),
    tool_definition(
        "join_task",
        "Bind this agent runtime workspace or session to an existing shared task.",
        schema(
            {
                "task_id": {"type": "string"},
                "agent": {"type": "string"},
                "workspace": {"type": "string"},
                "session_id": {"type": "string"},
            },
            ["task_id", "agent"],
        ),
    ),
    tool_definition(
        "get_task_context",
        "Read the task, recent shared events, active locks, bindings, and pending approvals before acting.",
        schema({"task_id": {"type": "string"}, "event_limit": {"type": "integer"}}, ["task_id"]),
    ),
    tool_definition(
        "publish_public_summary",
        "Publish a concise public plan, observation, risk, blocker, or decision. Do not provide private chain-of-thought.",
        schema(
            {
                "task_id": {"type": "string"},
                "agent": {"type": "string"},
                "kind": {"type": "string", "enum": ["plan", "observation", "risk", "blocker", "decision"]},
                "summary": {"type": "string"},
                "evidence": {"type": "array", "items": {"type": "string"}},
                "alternatives": {"type": "array", "items": {"type": "string"}},
                "confidence": {"type": "string"},
            },
            ["task_id", "agent", "kind", "summary"],
        ),
    ),
    tool_definition(
        "claim_resource",
        "Claim a file or directory with a renewable lease; returns a conflict instead of overwriting another agent's claim.",
        schema(
            {
                "task_id": {"type": "string"},
                "agent": {"type": "string"},
                "resource": {"type": "string"},
                "mode": {"type": "string", "enum": ["read", "write"]},
                "lease_seconds": {"type": "integer"},
                "reason": {"type": "string"},
            },
            ["task_id", "agent", "resource"],
        ),
    ),
    tool_definition("list_resource_locks", "List active cross-agent resource claims.", schema({})),
    tool_definition(
        "release_resource",
        "Release a resource claim owned by this agent.",
        schema({"lock_id": {"type": "string"}, "agent": {"type": "string"}}, ["lock_id", "agent"]),
    ),
    tool_definition(
        "publish_verification",
        "Publish an evidence-backed verification result for shared work.",
        schema(
            {
                "task_id": {"type": "string"},
                "agent": {"type": "string"},
                "result": {"type": "string", "enum": ["passed", "failed", "inconclusive"]},
                "method": {"type": "string"},
                "evidence": {"type": "array", "items": {"type": "string"}},
                "target_event_id": {"type": "string"},
            },
            ["task_id", "agent", "result"],
        ),
    ),
    tool_definition(
        "get_supervision_status",
        "Read active supervision policies and open alerts for a shared task.",
        schema({"task_id": {"type": "string"}}, ["task_id"]),
    ),
    tool_definition(
        "respond_to_supervision_alert",
        "Publish an agent response or proposed correction for an alert. This cannot resolve or dismiss the alert.",
        schema(
            {
                "alert_id": {"type": "string"},
                "agent": {"type": "string"},
                "response": {"type": "string"},
                "proposed_correction": {"type": "string"},
            },
            ["alert_id", "agent", "response"],
        ),
    ),
]


class BoardMcpServer:
    def __init__(self, store: BoardStore):
        self.store = store
        self.handlers: dict[str, Callable[[dict[str, Any]], Any]] = {
            "codex_session_start": self.codex_session_start,
            "board_status": self.board_status,
            "create_task": self.create_task,
            "list_tasks": self.list_tasks,
            "publish_shell_intent": self.publish_shell_intent,
            "check_approval": self.check_approval,
            "run_approved_shell": self.run_approved_shell,
            "list_events": self.list_events,
            "read_artifact": self.read_artifact,
            "record_enforcement_gap": self.record_enforcement_gap,
            "publish_external_thought_summary": self.publish_external_thought_summary,
            "join_task": self.join_task,
            "get_task_context": self.get_task_context,
            "publish_public_summary": self.publish_public_summary,
            "claim_resource": self.claim_resource,
            "list_resource_locks": self.list_resource_locks,
            "release_resource": self.release_resource,
            "publish_verification": self.publish_verification,
            "get_supervision_status": self.get_supervision_status,
            "respond_to_supervision_alert": self.respond_to_supervision_alert,
        }

    def codex_session_start(self, args: dict[str, Any]) -> dict[str, Any]:
        task_id = args.get("task_id")
        if task_id is not None and not isinstance(task_id, str):
            raise ValueError("task_id must be a string")
        agent = args.get("agent", "codex")
        if not isinstance(agent, str) or not agent:
            agent = "codex"
        summary = args.get("summary", "")
        if not isinstance(summary, str):
            raise ValueError("summary must be a string")
        return start_codex_adapter_session(
            self.store,
            task_id=task_id,
            agent=agent,
            summary=summary,
            source="board-mcp",
        )

    def board_status(self, args: dict[str, Any]) -> dict[str, Any]:
        status = build_codex_adapter_status(self.store)
        status["mcp"]["server_info"] = {"name": SERVER_NAME, "version": SERVER_VERSION}
        status["available_tools"] = [tool["name"] for tool in TOOLS]
        return status

    def create_task(self, args: dict[str, Any]) -> dict[str, Any]:
        title = args.get("title")
        if not isinstance(title, str) or not title.strip():
            raise ValueError("title is required")
        description = args.get("description", "")
        if not isinstance(description, str):
            raise ValueError("description must be a string")
        return self.store.create_task(title=title, description=description)

    def list_tasks(self, args: dict[str, Any]) -> list[dict[str, Any]]:
        return self.store.list_tasks()

    def publish_shell_intent(self, args: dict[str, Any]) -> dict[str, Any]:
        task_id = str(args.get("task_id", ""))
        command_args = normalize_string_list(args.get("command_args"), "command_args")
        command_text = render_command(command_args)
        reason = args.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("reason is required")
        policy_decision = evaluate_command_policy(
            self.store,
            command_args=command_args,
            command_text=command_text,
        )
        if not policy_decision["allowed_to_request"]:
            event = self.store.post_event(
                event_type="policy_blocked_intent",
                agent_id=args.get("agent", "codex") if isinstance(args.get("agent", "codex"), str) else "codex",
                task_id=task_id,
                summary=f"MCP policy blocked shell intent: {command_text}",
                payload={
                    "adapter": "codex-mcp",
                    "adapter_version": SERVER_VERSION,
                    "action_type": "shell_command",
                    "command": command_text,
                    "command_args": command_args,
                    "reason": reason,
                    "risk": args.get("risk", "") if isinstance(args.get("risk", ""), str) else "",
                    "expected_output": args.get("expected_output", "") if isinstance(args.get("expected_output", ""), str) else "",
                    "requires_approval": False,
                    "enforcement_level": "MCP-cooperative",
                    "hard_enforcement": False,
                    "policy": policy_decision,
                },
                source="policy-gatekeeper",
                confidence=args.get("confidence", "") if isinstance(args.get("confidence", ""), str) else "",
            )
            return {
                "state": "policy_blocked",
                "status": "not_executed",
                "event": event,
                "policy": policy_decision,
                "next": "Revise the command or change policy outside the agent MCP toolset.",
            }
        payload = {
            "adapter": "codex-mcp",
            "adapter_version": SERVER_VERSION,
            "action_type": "shell_command",
            "command": command_text,
            "command_args": command_args,
            "reason": reason,
            "risk": args.get("risk", "") if isinstance(args.get("risk", ""), str) else "",
            "expected_output": args.get("expected_output", "") if isinstance(args.get("expected_output", ""), str) else "",
            "requires_approval": True,
            "enforcement_level": "MCP-cooperative",
            "hard_enforcement": False,
            "policy": policy_decision,
        }
        evidence = optional_string_list(args.get("evidence"), "evidence")
        if evidence:
            payload["evidence"] = evidence
        event = self.store.post_event(
            event_type="intent_to_act",
            agent_id=args.get("agent", "codex") if isinstance(args.get("agent", "codex"), str) else "codex",
            task_id=task_id,
            summary=f"MCP intent to run shell command: {command_text}",
            payload=payload,
            source="board-mcp",
            confidence=args.get("confidence", "") if isinstance(args.get("confidence", ""), str) else "",
        )
        gate = self.store.check_shell_command(task_id, command_text)
        return {
            "state": "waiting_for_approval",
            "status": "not_executed",
            "intent_event": event,
            "gate": gate,
            "next": "Human approval is required outside the agent MCP toolset.",
        }

    def check_approval(self, args: dict[str, Any]) -> dict[str, Any]:
        task_id = str(args.get("task_id", ""))
        command_args = normalize_string_list(args.get("command_args"), "command_args")
        return check_shell_command_with_policy(self.store, task_id=task_id, command_args=command_args)

    def run_approved_shell(self, args: dict[str, Any]) -> dict[str, Any]:
        task_id = str(args.get("task_id", ""))
        command_args = normalize_string_list(args.get("command_args"), "command_args")
        command_text = render_command(command_args)
        timeout_arg = args.get("timeout", 300)
        timeout = timeout_arg if isinstance(timeout_arg, int) and timeout_arg > 0 else 300
        gate = check_shell_command_with_policy(
            self.store,
            task_id=task_id,
            command_args=command_args,
            timeout=timeout,
        )
        if not gate["allowed"]:
            return {"status": "blocked", "executed": False, "gate": gate}

        cwd_arg = args.get("cwd", "")
        cwd = str(Path(cwd_arg).resolve()) if isinstance(cwd_arg, str) and cwd_arg else str(self.store.paths.root)
        agent = args.get("agent", "codex")
        if not isinstance(agent, str) or not agent:
            agent = "codex"

        start_event = self.store.post_event(
            event_type="tool_call_started",
            agent_id=agent,
            task_id=task_id,
            summary=f"MCP run shell command: {command_text}",
            payload={
                "action_type": "shell_command",
                "command": command_text,
                "command_args": command_args,
                "cwd": cwd,
                "approved_intent": gate.get("matched_intent", {}),
                "surface": "board-mcp",
            },
            source="board-mcp",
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
                timeout=timeout,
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
            error = f"Command timed out after {timeout} seconds"
            stdout = exc.stdout or ""
            stderr = (exc.stderr or "") + ("\n" if exc.stderr else "") + error
            runner_exit = 124

        artifact = write_command_artifact(
            self.store,
            task_id=task_id,
            start_event_id=start_event["id"],
            command_text=command_text,
            cwd=cwd,
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            error=error,
        )
        finish_event = self.store.post_event(
            event_type="tool_call_finished",
            agent_id=agent,
            task_id=task_id,
            summary=f"MCP shell command finished: {command_text}",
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
                "surface": "board-mcp",
            },
            source="board-mcp",
            parent_event_id=start_event["id"],
        )
        return {
            "status": "finished",
            "executed": True,
            "gate": gate,
            "start_event_id": start_event["id"],
            "finish_event_id": finish_event["id"],
            "artifact": artifact,
            "exit_code": exit_code,
            "runner_exit": runner_exit,
        }

    def list_events(self, args: dict[str, Any]) -> list[dict[str, Any]]:
        task_id = args.get("task_id")
        if task_id is not None and not isinstance(task_id, str):
            raise ValueError("task_id must be a string")
        limit_arg = args.get("limit", 50)
        limit = limit_arg if isinstance(limit_arg, int) and limit_arg > 0 else 50
        return self.store.list_events(task_id=task_id, limit=limit)

    def read_artifact(self, args: dict[str, Any]) -> dict[str, Any]:
        path = args.get("path")
        if not isinstance(path, str) or not path:
            raise ValueError("path is required")
        root = self.store.paths.root.resolve()
        artifact_path = (root / path).resolve()
        if root not in artifact_path.parents and artifact_path != root:
            raise ValueError("artifact path must stay inside the project root")
        if not artifact_path.exists():
            raise ValueError(f"artifact not found: {path}")
        return {"path": path, "text": artifact_path.read_text(encoding="utf-8-sig")}

    def record_enforcement_gap(self, args: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "adapter": "codex-mcp",
            "adapter_version": SERVER_VERSION,
            "surface": args.get("surface"),
            "expected_control": args.get("expected_control"),
            "observed_behavior": args.get("observed_behavior"),
            "impact": args.get("impact"),
            "recommended_level": args.get("recommended_level", "L1"),
        }
        for field in ("surface", "expected_control", "observed_behavior", "impact"):
            if not isinstance(payload[field], str) or not payload[field]:
                raise ValueError(f"{field} is required")
        evidence = optional_string_list(args.get("evidence"), "evidence")
        if evidence:
            payload["evidence"] = evidence
        agent = args.get("agent", "codex")
        if not isinstance(agent, str) or not agent:
            agent = "codex"
        task_id = args.get("task_id")
        if task_id is not None and not isinstance(task_id, str):
            raise ValueError("task_id must be a string")
        event = self.store.post_event(
            event_type="adapter_enforcement_gap",
            agent_id=agent,
            task_id=task_id,
            summary=f"MCP enforcement gap: {payload['surface']}",
            payload=payload,
            source="board-mcp",
        )
        return {"state": "enforcement_gap", "event": event}

    def publish_external_thought_summary(self, args: dict[str, Any]) -> dict[str, Any]:
        summary = args.get("summary")
        source_surface = args.get("source_surface")
        if not isinstance(summary, str) or not summary.strip():
            raise ValueError("summary is required")
        if not isinstance(source_surface, str) or not source_surface.strip():
            raise ValueError("source_surface is required")
        agent = args.get("agent", "codex")
        if not isinstance(agent, str) or not agent:
            agent = "codex"
        task_id = args.get("task_id")
        if task_id is not None and not isinstance(task_id, str):
            raise ValueError("task_id must be a string")
        payload = {
            "summary": summary,
            "source_surface": source_surface,
            "raw_access": bool(args.get("raw_access", False)),
            "summary_access": bool(args.get("summary_access", True)),
            "signature_present": bool(args.get("signature_present", False)),
            "private_chain_of_thought": False,
        }
        event = self.store.post_event(
            event_type="external_thought_summary",
            agent_id=agent,
            task_id=task_id,
            summary=f"External thought summary from {source_surface}",
            payload=payload,
            source="board-mcp",
            confidence=args.get("confidence", "") if isinstance(args.get("confidence", ""), str) else "",
        )
        return {"event": event}

    def join_task(self, args: dict[str, Any]) -> dict[str, Any]:
        task_id = required_string(args, "task_id")
        agent = required_string(args, "agent")
        workspace = args.get("workspace")
        if not isinstance(workspace, str) or not workspace:
            workspace = str(self.store.paths.root)
        session_id = args.get("session_id", "")
        if not isinstance(session_id, str):
            raise ValueError("session_id must be a string")
        binding = self.store.bind_runtime(
            agent_id=agent,
            task_id=task_id,
            workspace=workspace,
            session_id=session_id,
            metadata={"created_by": "board-mcp"},
        )
        event = self.store.post_event(
            event_type="runtime_bound",
            agent_id=agent,
            task_id=task_id,
            summary=f"{agent} joined shared task",
            payload={"binding": binding},
            source="board-mcp",
        )
        return {"binding": binding, "event": event}

    def get_task_context(self, args: dict[str, Any]) -> dict[str, Any]:
        task_id = required_string(args, "task_id")
        limit_arg = args.get("event_limit", 100)
        limit = limit_arg if isinstance(limit_arg, int) and 0 < limit_arg <= 500 else 100
        return {
            "task": self.store.get_task(task_id),
            # Keep current instructions visible even after hundreds of tool records.
            "recent_coordination": self.store.list_recent_task_events(task_id, 20, coordination_only=True),
            "events": self.store.list_recent_task_events(task_id, limit),
            "pending_approvals": [item for item in self.store.list_approvals("pending") if item.get("task_id") == task_id],
            "active_locks": [item for item in self.store.list_locks() if item.get("task_id") == task_id],
            "bindings": [item for item in self.store.list_runtime_bindings() if item.get("task_id") == task_id],
            "supervision_policies": self.store.list_supervision_policies(task_id, active_only=True),
            "open_supervision_alerts": self.store.list_supervision_alerts(task_id, status="open"),
            "reasoning_boundary": "Public summaries and visible outputs only; private chain-of-thought is not requested.",
        }

    def publish_public_summary(self, args: dict[str, Any]) -> dict[str, Any]:
        task_id = required_string(args, "task_id")
        agent = required_string(args, "agent")
        kind = required_string(args, "kind")
        if kind not in {"plan", "observation", "risk", "blocker", "decision"}:
            raise ValueError("kind must be plan, observation, risk, blocker, or decision")
        summary = required_string(args, "summary")
        evidence = optional_string_list(args.get("evidence"), "evidence")
        alternatives = optional_string_list(args.get("alternatives"), "alternatives")
        if kind == "decision":
            return self.store.record_decision(
                task_id=task_id,
                agent_id=agent,
                status="proposed",
                summary=summary,
                rationale="; ".join(evidence),
                options=alternatives,
            )
        event = self.store.post_event(
            event_type=f"public_{kind}",
            agent_id=agent,
            task_id=task_id,
            summary=summary,
            payload={
                "kind": kind,
                "summary": summary,
                "evidence": evidence,
                "alternatives": alternatives,
                "private_chain_of_thought": False,
            },
            source="board-mcp",
            confidence=args.get("confidence", "") if isinstance(args.get("confidence", ""), str) else "",
        )
        return {"event": event}

    def claim_resource(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.store.acquire_lock(
            task_id=required_string(args, "task_id"),
            agent_id=required_string(args, "agent"),
            resource=required_string(args, "resource"),
            mode=args.get("mode", "write") if isinstance(args.get("mode", "write"), str) else "write",
            lease_seconds=args.get("lease_seconds", 900) if isinstance(args.get("lease_seconds", 900), int) else 900,
            reason=args.get("reason", "") if isinstance(args.get("reason", ""), str) else "",
        )

    def list_resource_locks(self, args: dict[str, Any]) -> list[dict[str, Any]]:
        return self.store.list_locks()

    def release_resource(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.store.release_lock(required_string(args, "lock_id"), agent_id=required_string(args, "agent"))

    def publish_verification(self, args: dict[str, Any]) -> dict[str, Any]:
        target = args.get("target_event_id")
        if target is not None and not isinstance(target, str):
            raise ValueError("target_event_id must be a string")
        return self.store.record_verification(
            task_id=required_string(args, "task_id"),
            agent_id=required_string(args, "agent"),
            result=required_string(args, "result"),
            method=args.get("method", "") if isinstance(args.get("method", ""), str) else "",
            evidence=optional_string_list(args.get("evidence"), "evidence"),
            target_event_id=target,
        )

    def get_supervision_status(self, args: dict[str, Any]) -> dict[str, Any]:
        task_id = required_string(args, "task_id")
        return {
            "task_id": task_id,
            "policies": self.store.list_supervision_policies(task_id, active_only=True),
            "open_alerts": self.store.list_supervision_alerts(task_id, status="open"),
            "authority": "Agents may read and respond. Only the human CLI/UI can resolve alerts or change policies.",
        }

    def respond_to_supervision_alert(self, args: dict[str, Any]) -> dict[str, Any]:
        alert_id = required_string(args, "alert_id")
        agent = required_string(args, "agent")
        response_text = required_string(args, "response")
        correction = args.get("proposed_correction", "")
        if not isinstance(correction, str):
            raise ValueError("proposed_correction must be a string")
        alert = self.store.get_supervision_alert(alert_id)
        event = self.store.post_event(
            event_type="supervision_response",
            agent_id=agent,
            task_id=alert["task_id"],
            summary=f"{agent} responded to supervision alert",
            payload={
                "alert_id": alert_id,
                "response": response_text,
                "proposed_correction": correction,
                "resolution_authority": False,
            },
            source="board-mcp",
            parent_event_id=alert["alert_event_id"],
        )
        return {"event": event, "alert": alert, "resolved": False}

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        handler = self.handlers.get(name)
        if not handler:
            return error_tool_result(f"Unknown tool: {name}")
        try:
            return text_tool_result(handler(arguments))
        except Exception as exc:
            return error_tool_result(str(exc))


def response(request_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def error_response(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def handle_message(server: BoardMcpServer, message: dict[str, Any]) -> dict[str, Any] | None:
    method = message.get("method")
    request_id = message.get("id")
    params = message.get("params") or {}

    if method == "initialize":
        return response(
            request_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": (
                    "Use this server to join a shared task, read other agents' context, publish public plans and "
                    "decisions, claim resources, coordinate actions, and verify evidence. Do not publish or claim "
                    "access to private chain-of-thought, hidden prompts, secrets, encrypted reasoning, or signatures. "
                    "Supported lifecycle hooks publish action intent automatically. This server intentionally exposes "
                    "no approval-granting tool; approval remains human or externally supervised."
                ),
            },
        )

    if method in {"notifications/initialized", "initialized"}:
        return None

    if method == "ping":
        return response(request_id, {})

    if method == "tools/list":
        return response(request_id, {"tools": TOOLS})

    if method == "tools/call":
        if not isinstance(params, dict):
            return error_response(request_id, -32602, "params must be an object")
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(name, str):
            return error_response(request_id, -32602, "tool name is required")
        if not isinstance(arguments, dict):
            return error_response(request_id, -32602, "tool arguments must be an object")
        return response(request_id, server.call_tool(name, arguments))

    if method in {"resources/list", "prompts/list"}:
        key = "resources" if method == "resources/list" else "prompts"
        return response(request_id, {key: []})

    return error_response(request_id, -32601, f"Method not found: {method}")


def run_stdio(server: BoardMcpServer) -> int:
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            message = json.loads(raw)
            if not isinstance(message, dict):
                raise ValueError("message must be an object")
            result = handle_message(server, message)
        except Exception as exc:
            result = error_response(None, -32700, str(exc))
        if result is not None:
            sys.stdout.write(json.dumps(result, separators=(",", ":")) + "\n")
            sys.stdout.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Shared reasoning board MCP server")
    parser.add_argument("--db", default=str(default_db_path()), help="Path to board SQLite database")
    args = parser.parse_args(argv)
    store = BoardStore(Path(args.db))
    store.init()
    return run_stdio(BoardMcpServer(store))


if __name__ == "__main__":
    raise SystemExit(main())
