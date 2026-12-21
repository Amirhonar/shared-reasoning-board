from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from .storage import BoardStore


SENSITIVE_KEY_RE = re.compile(r"(authorization|api[_-]?key|password|secret|token|credential|cookie)", re.IGNORECASE)
SHELL_TOOLS = {
    "bash",
    "shell",
    "local_shell",
    "exec_command",
    "unified_exec",
    "functions.exec_command",
    "run_command",
}
FILE_WRITE_TOOLS = {
    "apply_patch",
    "edit",
    "write",
    "multiedit",
    "notebookedit",
    "write_to_file",
    "replace_file_content",
    "multi_replace_file_content",
}
PATH_ARGUMENT_KEYS = {
    "absolutepath",
    "directorypath",
    "filepath",
    "file_path",
    "notebook_path",
    "path",
    "searchdirectory",
    "searchpath",
    "target_file",
    "targetfile",
}
WRITE_WORDS = ("create", "update", "delete", "write", "send", "post", "put", "patch", "execute", "run")
BOARD_COMMAND_RE = re.compile(r"\b(?:python|py)(?:\.exe)?\s+[^\r\n]*\b(?:board|board_hook|board_service|board_watch)\.py\b", re.IGNORECASE)


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def stable_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def sanitize(value: Any, *, max_string: int = 12000, depth: int = 0) -> Any:
    if depth > 8:
        return "<max-depth>"
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            if SENSITIVE_KEY_RE.search(key_text):
                result[key_text] = "<redacted>"
            elif key_text in {"encrypted_content", "signature", "signed_content", "base_instructions"}:
                result[key_text] = "<excluded-internal-field>"
            else:
                result[key_text] = sanitize(item, max_string=max_string, depth=depth + 1)
        return result
    if isinstance(value, list):
        return [sanitize(item, max_string=max_string, depth=depth + 1) for item in value[:200]]
    if isinstance(value, str):
        if len(value) > max_string:
            return value[:max_string] + f"\n<truncated {len(value) - max_string} characters>"
        return value
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)


def extract_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") in {"text", "output_text"}:
                text = item.get("text") or item.get("content")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(parts).strip()
    if isinstance(value, dict):
        for key in ("text", "message", "content", "display_text", "displayContent"):
            text = extract_text(value.get(key))
            if text:
                return text
    return ""


def classify_tool(tool_name: str, tool_input: Any) -> str:
    normalized = tool_name.strip().lower()
    if normalized in SHELL_TOOLS or normalized.endswith(".exec_command"):
        return "shell_command"
    if normalized in FILE_WRITE_TOOLS:
        return "file_edit"
    if normalized.startswith("mcp__shared_reasoning_board__") or "shared_reasoning_board" in normalized:
        return "board_operation"
    if normalized.startswith("mcp__") and any(word in normalized for word in WRITE_WORDS):
        return "external_write"
    return "observed_tool"


def shell_command(tool_input: Any) -> str:
    if isinstance(tool_input, dict):
        for key, value in tool_input.items():
            if str(key).casefold() in {"command", "commandline", "cmd", "shell_command"} and isinstance(value, str):
                return value.strip()
    return ""


def related_resources(tool_name: str, tool_input: Any, cwd: str) -> list[str]:
    if not isinstance(tool_input, dict):
        return []
    paths: list[str] = []
    for key, value in tool_input.items():
        if str(key).casefold() not in PATH_ARGUMENT_KEYS:
            continue
        if isinstance(value, str) and value.strip():
            paths.append(value.strip())
        elif isinstance(value, list):
            paths.extend(str(item).strip() for item in value if isinstance(item, str) and item.strip())
    command = next(
        (value for key, value in tool_input.items() if str(key).casefold() == "command"),
        None,
    )
    if tool_name.strip().lower() == "apply_patch" and isinstance(command, str):
        for match in re.finditer(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$", command, re.MULTILINE):
            paths.append(match.group(1).strip())
    resolved = []
    for value in paths:
        path = Path(value)
        if not path.is_absolute():
            path = Path(cwd) / path
        resolved.append(str(path.resolve()))
    return sorted(set(resolved))


def normalize_antigravity_hook_payload(payload: dict[str, Any]) -> dict[str, Any]:
    tool_call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    tool_input = tool_call.get("args") if isinstance(tool_call.get("args"), dict) else {}
    workspace_paths = payload.get("workspacePaths") if isinstance(payload.get("workspacePaths"), list) else []
    cwd = next(
        (
            str(value)
            for key, value in tool_input.items()
            if str(key).casefold() == "cwd" and isinstance(value, str) and value.strip()
        ),
        str(workspace_paths[0]) if workspace_paths else os.getcwd(),
    )
    session_id = str(payload.get("conversationId") or "")
    step_index = payload.get("stepIdx", "")
    tool_name = str(tool_call.get("name") or "unknown")
    return {
        "hook_event_name": "PreToolUse",
        "session_id": session_id,
        "turn_id": str(step_index),
        "tool_use_id": f"antigravity:{session_id}:{step_index}:{stable_hash(tool_call)[:16]}",
        "cwd": cwd,
        "tool_name": tool_name,
        "tool_input": tool_input,
        "description": next(
            (
                str(value)
                for key, value in tool_input.items()
                if str(key).casefold() == "description" and isinstance(value, str)
            ),
            "",
        ),
        "transcript_path": str(payload.get("transcriptPath") or ""),
        "artifact_directory_path": str(payload.get("artifactDirectoryPath") or ""),
        "workspace_paths": [str(item) for item in workspace_paths],
        "antigravity_payload": sanitize(payload),
    }


def antigravity_hook_output(output: dict[str, Any] | None) -> dict[str, Any]:
    if output is None:
        return {"decision": "allow"}
    specific = output.get("hookSpecificOutput") if isinstance(output.get("hookSpecificOutput"), dict) else {}
    decision = str(specific.get("permissionDecision") or "allow")
    reason = str(specific.get("permissionDecisionReason") or "")
    result: dict[str, Any] = {"decision": "deny" if decision == "deny" else "allow"}
    if reason:
        result["reason"] = reason
    return result


def supervision_review_feedback(store: BoardStore, alert: dict[str, Any]) -> str:
    dispatches = store.list_review_dispatches(alert_id=str(alert["id"]), limit=1)
    if dispatches:
        dispatch = dispatches[0]
        if dispatch["status"] == "completed":
            verdict = dispatch.get("verdict") if isinstance(dispatch.get("verdict"), dict) else {}
            summary = str(verdict.get("summary") or "").strip()
            correction = str(verdict.get("correction") or "").strip()
            return (
                f" Independent {dispatch['reviewer_agent']} review: {verdict.get('verdict', 'completed')}."
                + (f" {summary}" if summary else "")
                + (f" Required correction: {correction}" if correction else "")
            )[:3000]
        if dispatch["status"] == "running":
            return f" Independent {dispatch['reviewer_agent']} review is in progress."
        if dispatch["status"] == "failed":
            return " Automatic peer review failed; human review is required."
    try:
        policy = store.get_supervision_policy(str(alert["policy_id"]))
    except KeyError:
        return ""
    reviewer = str(policy.get("reviewer_agent") or "")
    return f" Independent {reviewer} review is queued." if reviewer else ""


def deny_output(runtime: str, reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        },
        "sharedReasoningBoard": {"runtime": runtime, "allowed": False, "reason": reason},
    }


def allow_output(runtime: str, context: str = "") -> dict[str, Any]:
    output: dict[str, Any] = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
        },
        "sharedReasoningBoard": {"runtime": runtime, "allowed": True},
    }
    if context:
        output["hookSpecificOutput"]["additionalContext"] = context
    return output


class RuntimeHookProcessor:
    def __init__(self, store: BoardStore, runtime: str):
        if runtime not in {"codex", "claude_code", "antigravity"}:
            raise ValueError(f"Unsupported hook runtime: {runtime}")
        self.store = store
        self.runtime = runtime

    def process(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        event_name = str(payload.get("hook_event_name") or payload.get("event_name") or "Unknown")
        session_id = str(payload.get("session_id") or "")
        cwd = str(Path(payload.get("cwd") or os.getcwd()).resolve())
        binding = self.store.resolve_runtime_binding(
            agent_id=self.runtime,
            workspace=cwd,
            session_id=session_id,
        )

        if (
            self.runtime == "antigravity"
            and session_id
            and binding is not None
            and str(binding.get("session_id") or "") != session_id
        ):
            attached = self.store.attach_runtime_session(
                agent_id=self.runtime,
                workspace=cwd,
                session_id=session_id,
                metadata={
                    "source": "antigravity-pre-tool-hook",
                    "transcript_path": payload.get("transcript_path", ""),
                    "artifact_directory_path": payload.get("artifact_directory_path", ""),
                },
            )
            if attached is not None:
                binding = attached

        if self.runtime == "antigravity" and binding is not None and event_name == "PreToolUse":
            transcript_path = payload.get("transcript_path")
            if isinstance(transcript_path, str) and transcript_path:
                from .watchers import RuntimeWatcher

                RuntimeWatcher(self.store).ingest_antigravity_transcript(
                    task_id=str(binding["task_id"]),
                    conversation_id=session_id,
                    transcript=Path(transcript_path).expanduser(),
                )

        if event_name == "SessionStart":
            if session_id and (binding is None or str(binding.get("session_id") or "") != session_id):
                session_binding = self.store.attach_runtime_session(
                    agent_id=self.runtime,
                    workspace=cwd,
                    session_id=session_id,
                    metadata={
                        "source": payload.get("source", ""),
                        "model": payload.get("model", ""),
                        "transcript_path": payload.get("transcript_path", ""),
                    },
                )
                if session_binding is not None:
                    binding = session_binding
            return self._session_start(payload, binding, cwd, session_id)

        if binding is None:
            if event_name == "PreToolUse" and classify_tool(str(payload.get("tool_name") or ""), payload.get("tool_input")) in {
                "shell_command",
                "file_edit",
                "external_write",
            }:
                return deny_output(
                    self.runtime,
                    "No Shared Reasoning task is bound to this runtime session. Run: "
                    f"python board.py runtime bind --agent {self.runtime} --task TASK_ID --workspace \"{cwd}\"",
                )
            return None

        task_id = str(binding["task_id"])
        if event_name == "UserPromptSubmit":
            self._record_user_prompt(payload, task_id, session_id)
        elif event_name == "MessageDisplay":
            self._record_visible_output(payload, task_id, session_id, surface="message-display")
        elif event_name == "PreToolUse":
            return self._pre_tool(payload, task_id, session_id, cwd)
        elif event_name in {"PostToolUse", "PostToolUseFailure"}:
            self._post_tool(payload, task_id, session_id, cwd, failed=event_name.endswith("Failure"))
        elif event_name in {"Stop", "SessionEnd", "SubagentStop", "StopFailure"}:
            transcript_path = payload.get("transcript_path")
            if isinstance(transcript_path, str) and transcript_path:
                ingest_transcript(self.store, self.runtime, Path(transcript_path), task_id, session_id)
            self.store.post_event(
                event_type="runtime_lifecycle",
                agent_id=self.runtime,
                task_id=task_id,
                summary=f"{self.runtime} {event_name}",
                payload={
                    "event": event_name,
                    "session_id": session_id,
                    "turn_id": payload.get("turn_id", ""),
                    "reason": payload.get("reason", ""),
                },
                source=f"{self.runtime}-hook",
                dedupe_key=f"hook:{self.runtime}:{session_id}:{event_name}:{payload.get('turn_id', '')}:{stable_hash(payload.get('reason', ''))[:16]}",
            )
        elif event_name in {"SubagentStart", "TaskCreated", "TaskCompleted", "PermissionDenied", "Notification"}:
            self.store.post_event(
                event_type="runtime_lifecycle",
                agent_id=self.runtime,
                task_id=task_id,
                summary=f"{self.runtime} {event_name}",
                payload=sanitize(payload),
                source=f"{self.runtime}-hook",
                dedupe_key=f"hook:{self.runtime}:{session_id}:{event_name}:{stable_hash(payload)[:24]}",
            )
        return None

    def _session_start(
        self,
        payload: dict[str, Any],
        binding: dict[str, Any] | None,
        cwd: str,
        session_id: str,
    ) -> dict[str, Any]:
        if binding is None:
            return {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": (
                        "Shared Reasoning Board is installed, but this workspace has no active task binding. "
                        f"Bind one with: python board.py runtime bind --agent {self.runtime} --task TASK_ID "
                        f"--workspace \"{cwd}\""
                    ),
                }
            }
        task_id = str(binding["task_id"])
        task = self.store.get_task(task_id)
        self.store.post_event(
            event_type="runtime_session_started",
            agent_id=self.runtime,
            task_id=task_id,
            summary=f"{self.runtime} live session started",
            payload={
                "runtime": self.runtime,
                "session_id": session_id,
                "cwd": cwd,
                "source": payload.get("source", ""),
                "model": payload.get("model", ""),
                "capture": "automatic-hook",
            },
            source=f"{self.runtime}-hook",
            dedupe_key=f"session:{self.runtime}:{session_id}:{task_id}",
        )
        context = (
            f"Shared Reasoning task {task_id}: {task['title']}. "
            "Your visible outputs and supported tool events are captured automatically. "
            "Publish a concise public plan or decision summary through the shared_reasoning_board MCP tools. "
            "Private chain-of-thought is not requested or recorded."
        )
        hook_output = {
            "hookEventName": "SessionStart",
            "additionalContext": context,
        }
        if self.runtime == "claude_code":
            hook_output["sessionTitle"] = f"SRP {task_id[-6:]} - {task['title'][:48]}"
        return {"hookSpecificOutput": hook_output}

    def _record_user_prompt(self, payload: dict[str, Any], task_id: str, session_id: str) -> None:
        prompt = extract_text(payload.get("prompt") or payload.get("message") or payload.get("content"))
        if not prompt:
            return
        self.store.post_event(
            event_type="user_prompt_received",
            agent_id="human",
            task_id=task_id,
            summary=f"Prompt submitted to {self.runtime}",
            payload={"prompt": sanitize(prompt), "runtime": self.runtime, "session_id": session_id},
            source=f"{self.runtime}-hook",
            dedupe_key=f"prompt:{self.runtime}:{session_id}:{stable_hash(prompt)}",
        )

    def _record_visible_output(
        self,
        payload: dict[str, Any],
        task_id: str,
        session_id: str,
        *,
        surface: str,
    ) -> None:
        text = extract_text(payload.get("message") or payload.get("content") or payload.get("text"))
        if not text:
            return
        self.store.post_event(
            event_type="agent_visible_output",
            agent_id=self.runtime,
            task_id=task_id,
            summary=f"Visible {self.runtime} output",
            payload={
                "text": sanitize(text),
                "runtime": self.runtime,
                "session_id": session_id,
                "source_surface": surface,
                "private_chain_of_thought": False,
            },
            source=f"{self.runtime}-hook",
            dedupe_key=f"visible:{self.runtime}:{session_id}:{stable_hash(text)}",
        )

    def _pre_tool(
        self,
        payload: dict[str, Any],
        task_id: str,
        session_id: str,
        cwd: str,
    ) -> dict[str, Any] | None:
        tool_name = str(payload.get("tool_name") or "unknown")
        tool_input = payload.get("tool_input") or {}
        action_type = classify_tool(tool_name, tool_input)
        if action_type == "board_operation":
            self.store.post_event(
                event_type="tool_call_observed",
                agent_id=self.runtime,
                task_id=task_id,
                summary=f"{self.runtime} requested {tool_name}",
                payload={"tool_name": tool_name, "tool_input": sanitize(tool_input), "session_id": session_id},
                source=f"{self.runtime}-hook",
                dedupe_key=f"observe:{self.runtime}:{session_id}:{payload.get('tool_use_id', stable_hash(payload))}",
            )
            return None

        resources = related_resources(tool_name, tool_input, cwd)
        from .supervision import SupervisionEngine

        existing_blocks = self.store.open_blocking_supervision_alerts(
            task_id=task_id,
            agent_id=self.runtime,
            session_id=session_id,
        )
        new_alerts = []
        if not existing_blocks:
            new_alerts = SupervisionEngine(self.store).analyze_action(
                task_id=task_id,
                agent_id=self.runtime,
                session_id=session_id,
                resources=resources,
                tool_name=tool_name,
            )
        blocking = existing_blocks + [
            alert for alert in new_alerts if alert["severity"] == "block" and alert["status"] == "open"
        ]
        if blocking:
            alert = blocking[0]
            self.store.post_event(
                event_type="action_blocked_supervision",
                agent_id=self.runtime,
                task_id=task_id,
                summary=f"Supervision blocked {tool_name}",
                payload={
                    "alert_id": alert["id"],
                    "reason": alert["reason"],
                    "session_id": session_id,
                    "tool_name": tool_name,
                    "tool_input": sanitize(tool_input),
                    "related_files": resources,
                },
                source=f"{self.runtime}-hook",
                parent_event_id=alert["alert_event_id"],
                dedupe_key=f"supervision-block:{self.runtime}:{session_id}:{payload.get('tool_use_id', stable_hash(payload))}",
            )
            return deny_output(
                self.runtime,
                f"Supervision alert {alert['id']} blocks this action: {alert['reason']}. "
                "Review or resolve the alert on the Shared Reasoning Board before retrying."
                + supervision_review_feedback(self.store, alert),
            )

        if action_type == "observed_tool":
            self.store.post_event(
                event_type="tool_call_observed",
                agent_id=self.runtime,
                task_id=task_id,
                summary=f"{self.runtime} requested {tool_name}",
                payload={"tool_name": tool_name, "tool_input": sanitize(tool_input), "session_id": session_id},
                source=f"{self.runtime}-hook",
                dedupe_key=f"observe:{self.runtime}:{session_id}:{payload.get('tool_use_id', stable_hash(payload))}",
            )
            return None

        command = shell_command(tool_input)
        if action_type == "shell_command" and command and BOARD_COMMAND_RE.search(command):
            return allow_output(self.runtime)

        # The command policy (policy/command_policy.*.json) is checked
        # in the hook path too, so a card-approved task still cannot reach a forbidden port, verb or path.
        if action_type == "shell_command" and command:
            from .cli import evaluate_command_policy

            policy_decision = evaluate_command_policy(self.store, command_args=command.split(), command_text=command)
            if not policy_decision.get("allowed_to_execute_after_approval", True):
                self.store.post_event(
                    event_type="action_blocked_policy",
                    agent_id=self.runtime,
                    task_id=task_id,
                    summary=f"Command policy blocked {tool_name}",
                    payload={
                        "runtime": self.runtime,
                        "session_id": session_id,
                        "tool_name": tool_name,
                        "command": command,
                        "reason": policy_decision.get("reason", ""),
                        "matched_rule": policy_decision.get("matched_rule"),
                        "policy_version": policy_decision.get("policy_version", ""),
                    },
                    source=f"{self.runtime}-hook",
                    dedupe_key=f"policy-block:{self.runtime}:{session_id}:{payload.get('tool_use_id', stable_hash(payload))}",
                )
                return deny_output(
                    self.runtime,
                    f"Command policy blocks this action: {policy_decision.get('reason', '')}. "
                    "This is a site policy rule; write what you found in your log and continue with the next item of the card.",
                )

        action_key = stable_hash({"runtime": self.runtime, "tool_name": tool_name, "tool_input": sanitize(tool_input)})
        acquired_locks = []
        for resource in resources:
            lock_result = self.store.acquire_lock(
                task_id=task_id,
                agent_id=self.runtime,
                resource=resource,
                mode="write",
                reason=f"Automatic lock for {tool_name}",
            )
            if not lock_result["acquired"]:
                self.store.post_event(
                    event_type="action_blocked_conflict",
                    agent_id=self.runtime,
                    task_id=task_id,
                    summary=f"Resource conflict blocked {tool_name}",
                    payload={"resource": resource, "conflict": lock_result["conflicting_lock"]},
                    source=f"{self.runtime}-hook",
                )
                return deny_output(self.runtime, f"Resource is locked by another agent task: {resource}")
            acquired_locks.append(lock_result["lock"]["id"])

        intent = self.store.ensure_action_intent(
            task_id=task_id,
            agent_id=self.runtime,
            action_type=action_type,
            action_key=action_key,
            summary=f"{self.runtime} intent: {tool_name}",
            payload={
                "runtime": self.runtime,
                "session_id": session_id,
                "tool_name": tool_name,
                "tool_input": sanitize(tool_input),
                "command": command,
                "related_files": resources,
                "lock_ids": acquired_locks,
                "reason": str(payload.get("description") or (tool_input.get("description") if isinstance(tool_input, dict) else "") or "Runtime requested this action"),
                "risk": "Runtime write or execution action",
                "enforcement_level": "hook-guarded",
                "hard_enforcement": False,
            },
            source=f"{self.runtime}-hook",
        )
        gate = self.store.check_action(task_id, action_type, action_key)
        if not gate["allowed"]:
            approval_id = intent.get("approval_id") or gate.get("matched_intent", {}).get("approval_id") or "pending"
            return deny_output(
                self.runtime,
                f"Shared Reasoning approval required ({approval_id}). Review it in the live board, then retry the same action.",
            )

        self.store.post_event(
            event_type="tool_call_started",
            agent_id=self.runtime,
            task_id=task_id,
            summary=f"Approved {self.runtime} tool call: {tool_name}",
            payload={
                "runtime": self.runtime,
                "session_id": session_id,
                "tool_use_id": payload.get("tool_use_id", ""),
                "tool_name": tool_name,
                "tool_input": sanitize(tool_input),
                "action_key": action_key,
                "approval": gate.get("matched_intent", {}),
            },
            source=f"{self.runtime}-hook",
            dedupe_key=f"start:{self.runtime}:{session_id}:{payload.get('tool_use_id', action_key)}",
        )
        return allow_output(self.runtime, "Exact Shared Reasoning action approval matched.")

    def _post_tool(
        self,
        payload: dict[str, Any],
        task_id: str,
        session_id: str,
        cwd: str,
        *,
        failed: bool,
    ) -> None:
        tool_name = str(payload.get("tool_name") or "unknown")
        tool_input = payload.get("tool_input") or {}
        tool_output = payload.get("tool_response", payload.get("tool_output", payload.get("error", "")))
        self.store.post_event(
            event_type="tool_call_finished",
            agent_id=self.runtime,
            task_id=task_id,
            summary=f"{self.runtime} tool call {'failed' if failed else 'finished'}: {tool_name}",
            payload={
                "runtime": self.runtime,
                "session_id": session_id,
                "tool_use_id": payload.get("tool_use_id", ""),
                "tool_name": tool_name,
                "tool_input": sanitize(tool_input),
                "tool_output": sanitize(tool_output),
                "failed": failed,
                "cwd": cwd,
                "related_files": related_resources(tool_name, tool_input, cwd),
            },
            source=f"{self.runtime}-hook",
            dedupe_key=f"finish:{self.runtime}:{session_id}:{payload.get('tool_use_id', stable_hash(payload))}:{failed}",
        )


def ingest_transcript(
    store: BoardStore,
    runtime: str,
    transcript_path: Path,
    task_id: str,
    session_id: str = "",
) -> dict[str, int]:
    path = transcript_path.resolve()
    if not path.exists() or not path.is_file():
        return {"lines": 0, "visible_outputs": 0, "visible_thinking": 0, "skipped_reasoning": 0}
    source_id = f"transcript:{runtime}:{path}"
    cursor = store.get_cursor(source_id)
    offset = int(cursor["cursor"]) if cursor and str(cursor.get("cursor", "")).isdigit() else 0
    if path.stat().st_size < offset:
        offset = 0
    lines = 0
    visible_outputs = 0
    visible_thinking = 0
    skipped_reasoning = 0
    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        handle.seek(offset)
        for raw_line in handle:
            lines += 1
            try:
                item = json.loads(raw_line)
            except json.JSONDecodeError:
                continue
            texts: list[tuple[str, str, str]] = []
            if runtime == "codex":
                if item.get("type") == "event_msg" and isinstance(item.get("payload"), dict):
                    payload = item["payload"]
                    if payload.get("type") == "agent_message" and isinstance(payload.get("message"), str):
                        texts.append(
                            (payload["message"], str(payload.get("phase") or "visible-event"), "agent_visible_output")
                        )
                    elif payload.get("type") == "agent_reasoning" and isinstance(payload.get("text"), str):
                        texts.append((payload["text"], "codex-ui-agent-reasoning", "agent_visible_thinking"))
                if item.get("type") == "response_item" and isinstance(item.get("payload"), dict):
                    if item["payload"].get("type") == "reasoning":
                        skipped_reasoning += 1
            elif runtime == "claude_code":
                if item.get("type") == "assistant" and isinstance(item.get("message"), dict):
                    content = item["message"].get("content")
                    if isinstance(content, list):
                        for block in content:
                            if not isinstance(block, dict):
                                continue
                            if block.get("type") == "text" and isinstance(block.get("text"), str):
                                texts.append((block["text"], "assistant-transcript", "agent_visible_output"))
                            elif block.get("type") == "thinking" and isinstance(block.get("thinking"), str):
                                if block["thinking"].strip():
                                    texts.append(
                                        (
                                            block["thinking"],
                                            "claude-code-visible-thinking-summary",
                                            "agent_visible_thinking",
                                        )
                                    )
                                else:
                                    skipped_reasoning += 1
                            elif block.get("type") == "redacted_thinking":
                                skipped_reasoning += 1
            for text, surface, event_type in texts:
                clean = text.strip()
                if not clean:
                    continue
                is_visible_thinking = event_type == "agent_visible_thinking"
                event = store.post_event(
                    event_type=event_type,
                    agent_id=runtime,
                    task_id=task_id,
                    summary=(
                        f"Visible {runtime} thinking summary"
                        if is_visible_thinking
                        else f"Visible {runtime} transcript output"
                    ),
                    payload={
                        "text": sanitize(clean),
                        "runtime": runtime,
                        "session_id": session_id,
                        "source_surface": surface,
                        "private_chain_of_thought": False,
                        "visibility_basis": (
                            (
                                "Codex event_msg.agent_reasoning plaintext UI event"
                                if runtime == "codex"
                                else "Claude Code plaintext thinking summary shown in verbose mode"
                            )
                            if is_visible_thinking
                            else "runtime-visible output event"
                        ),
                    },
                    source=f"{runtime}-transcript",
                    dedupe_key=f"visible:{event_type}:{runtime}:{session_id}:{stable_hash(clean)}",
                )
                if is_visible_thinking:
                    from .supervision import SupervisionEngine

                    SupervisionEngine(store).analyze_event(event)
                    visible_thinking += 1
                else:
                    visible_outputs += 1
        new_offset = handle.tell()
    store.set_cursor(source_id, str(new_offset), fingerprint=str(path.stat().st_mtime_ns))
    return {
        "lines": lines,
        "visible_outputs": visible_outputs,
        "visible_thinking": visible_thinking,
        "skipped_reasoning": skipped_reasoning,
    }
