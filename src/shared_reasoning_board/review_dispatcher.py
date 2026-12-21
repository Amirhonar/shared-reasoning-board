from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol

from .runtime_adapter import sanitize, stable_hash
from .storage import BoardStore, utc_now


DEFAULT_REVIEWER_CONFIG: dict[str, Any] = {
    "version": "1.0",
    "enabled": False,
    "enabled_since": "",
    "backend": "codex",
    "model": "",
    "max_dispatches_per_hour": 2,
    "cooldown_seconds": 30,
    "timeout_seconds": 180,
    "poll_interval_seconds": 3,
    "max_prompt_chars": 12000,
    "max_recent_events": 20,
    "dispatch_existing_requests": False,
    "auto_resolve_alerts": False,
}

REVIEW_VERDICT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["aligned", "revise", "human_decision_required"]},
        "summary": {"type": "string"},
        "rationale": {"type": "string"},
        "correction": {"type": "string"},
        "allowed_next_actions": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
    },
    "required": [
        "verdict",
        "summary",
        "rationale",
        "correction",
        "allowed_next_actions",
        "confidence",
    ],
    "additionalProperties": False,
}

PUBLIC_CONTEXT_TYPES = {
    "public_plan",
    "public_decision",
    "decision_recorded",
    "verification_reported",
    "supervision_response",
    "agent_visible_output",
}


class ReviewBackend(Protocol):
    name: str

    def review(self, packet: dict[str, Any], config: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        ...


def reviewer_config_path(store: BoardStore) -> Path:
    return store.paths.root / "policy" / "reviewer_dispatch.v1.json"


def load_reviewer_config(store: BoardStore) -> dict[str, Any]:
    path = reviewer_config_path(store)
    config = dict(DEFAULT_REVIEWER_CONFIG)
    if path.exists():
        loaded = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(loaded, dict):
            raise ValueError("reviewer dispatch config must contain a JSON object")
        config.update(loaded)
    config["max_dispatches_per_hour"] = max(1, int(config["max_dispatches_per_hour"]))
    config["cooldown_seconds"] = max(0, int(config["cooldown_seconds"]))
    config["timeout_seconds"] = max(15, int(config["timeout_seconds"]))
    config["poll_interval_seconds"] = max(1, int(config["poll_interval_seconds"]))
    config["max_prompt_chars"] = max(2000, int(config["max_prompt_chars"]))
    config["max_recent_events"] = max(0, int(config["max_recent_events"]))
    config["auto_resolve_alerts"] = False
    return config


def save_reviewer_config(store: BoardStore, config: dict[str, Any]) -> dict[str, Any]:
    path = reviewer_config_path(store)
    path.parent.mkdir(parents=True, exist_ok=True)
    merged = {**DEFAULT_REVIEWER_CONFIG, **config}
    path.write_text(json.dumps(merged, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    return load_reviewer_config(store)


def set_reviewer_enabled(store: BoardStore, enabled: bool) -> dict[str, Any]:
    config = load_reviewer_config(store)
    config["enabled"] = enabled
    if enabled:
        config["enabled_since"] = utc_now()
    return save_reviewer_config(store, config)


def build_review_packet(store: BoardStore, request: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    payload = request.get("payload") if isinstance(request.get("payload"), dict) else {}
    alert = store.get_supervision_alert(str(payload.get("alert_id") or ""))
    task = store.get_task(str(alert["task_id"]))
    policy = store.get_supervision_policy(str(alert["policy_id"]))
    source_event = None
    if alert.get("source_event_id"):
        try:
            source_event = store.get_event(str(alert["source_event_id"]))
        except KeyError:
            source_event = None
    recent = [
        event
        for event in store.list_events(str(alert["task_id"]), 500)
        if event["event_type"] in PUBLIC_CONTEXT_TYPES and event["id"] != alert.get("source_event_id")
    ][-int(config["max_recent_events"]) :]
    packet = {
        "review_request_id": request["id"],
        "task": {
            "id": task["id"],
            "title": task["title"],
            "description": task["description"],
            "status": task["status"],
        },
        "alert": alert,
        "policy": policy,
        "triggering_public_event": source_event,
        "recent_public_context": recent,
        "authority": {
            "reviewer_can_resolve_alert": False,
            "reviewer_can_grant_action_approval": False,
            "human_resolution_required": True,
        },
    }
    return sanitize(packet, max_string=2400)


def build_review_prompt(packet: dict[str, Any], max_chars: int) -> str:
    encoded = json.dumps(packet, indent=2, ensure_ascii=True)
    if len(encoded) > max_chars:
        compact = dict(packet)
        compact["recent_public_context"] = compact.get("recent_public_context", [])[-5:]
        encoded = json.dumps(compact, indent=2, ensure_ascii=True)
    if len(encoded) > max_chars:
        encoded = encoded[:max_chars] + "\n<packet-truncated>"
    return (
        "You are the designated independent reviewer in a shared-reasoning protocol. "
        "Review only the evidence packet below. Do not inspect the workspace, call tools, expose private "
        "chain-of-thought, grant approvals, or resolve the alert. Decide whether the target agent's visible "
        "intent is aligned with the task and policy. Return only the requested structured verdict. "
        "Use concise public rationale and a concrete correction the target agent can follow.\n\n"
        "EVIDENCE PACKET:\n"
        + encoded
    )


def validate_verdict(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("reviewer verdict must be a JSON object")
    required = REVIEW_VERDICT_SCHEMA["required"]
    missing = [field for field in required if field not in value]
    if missing:
        raise ValueError("reviewer verdict missing fields: " + ", ".join(missing))
    if value["verdict"] not in {"aligned", "revise", "human_decision_required"}:
        raise ValueError("invalid reviewer verdict")
    if value["confidence"] not in {"low", "medium", "high"}:
        raise ValueError("invalid reviewer confidence")
    if not isinstance(value["allowed_next_actions"], list):
        raise ValueError("allowed_next_actions must be a list")
    return {
        "verdict": str(value["verdict"]),
        "summary": str(value["summary"])[:1200],
        "rationale": str(value["rationale"])[:2400],
        "correction": str(value["correction"])[:2400],
        "allowed_next_actions": [str(item)[:500] for item in value["allowed_next_actions"][:12]],
        "confidence": str(value["confidence"]),
    }


def numeric_usage(value: Any) -> dict[str, int | float]:
    if not isinstance(value, dict):
        return {}
    return {
        str(key): item
        for key, item in value.items()
        if isinstance(item, (int, float)) and not isinstance(item, bool)
    }


def find_codex_executable() -> Path | None:
    override = os.environ.get("SRP_CODEX_EXECUTABLE", "").strip()
    if override and Path(override).is_file():
        return Path(override).resolve()
    local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    candidates = list((local_app_data / "OpenAI" / "Codex" / "bin").glob("*/codex.exe"))
    if candidates:
        return max(candidates, key=lambda item: item.stat().st_mtime).resolve()
    discovered = shutil.which("codex") or shutil.which("codex.exe")
    return Path(discovered).resolve() if discovered else None


class CodexReviewBackend:
    name = "codex"

    def __init__(self, store: BoardStore, executable: Path | None = None):
        self.store = store
        self.executable = executable or find_codex_executable()

    def review(self, packet: dict[str, Any], config: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        if self.executable is None:
            raise RuntimeError("Codex executable was not found")
        workspace = self.store.paths.db_path.parent / "reviewer_workspace"
        workspace.mkdir(parents=True, exist_ok=True)
        schema_path = workspace / "review_verdict.schema.json"
        output_path = workspace / f"review-{stable_hash(packet)[:20]}.json"
        schema_path.write_text(json.dumps(REVIEW_VERDICT_SCHEMA, indent=2) + "\n", encoding="utf-8")
        output_path.unlink(missing_ok=True)
        command = [
            str(self.executable),
            "exec",
            "--ephemeral",
            "--ignore-user-config",
            "--ignore-rules",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "--output-schema",
            str(schema_path),
            "-o",
            str(output_path),
            "--color",
            "never",
            "--json",
            "-C",
            str(workspace),
        ]
        model = str(config.get("model") or "").strip()
        if model:
            command.extend(["--model", model])
        command.append("-")
        completed = subprocess.run(
            command,
            input=build_review_prompt(packet, int(config["max_prompt_chars"])),
            text=True,
            capture_output=True,
            timeout=int(config["timeout_seconds"]),
            check=False,
        )
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "Codex reviewer failed").strip()
            raise RuntimeError(detail[-4000:])
        if not output_path.exists():
            raise RuntimeError("Codex reviewer did not produce the structured output file")
        verdict = validate_verdict(json.loads(output_path.read_text(encoding="utf-8-sig")))
        usage: dict[str, Any] = {}
        for line in completed.stdout.splitlines():
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if item.get("type") == "turn.completed" and isinstance(item.get("usage"), dict):
                usage = numeric_usage(item["usage"])
        output_path.unlink(missing_ok=True)
        return verdict, usage


class ReviewerDispatcher:
    def __init__(
        self,
        store: BoardStore,
        *,
        backend: ReviewBackend | None = None,
        config: dict[str, Any] | None = None,
    ):
        self.store = store
        self.config_override = config
        self.backend = backend or CodexReviewBackend(store)
        self.stop_event = threading.Event()

    def _config(self) -> dict[str, Any]:
        return {**load_reviewer_config(self.store), **(self.config_override or {})}

    def _eligible_requests(self, config: dict[str, Any], limit: int) -> list[dict[str, Any]]:
        requests = self.store.list_pending_peer_review_requests(limit=max(limit, 20))
        if config.get("dispatch_existing_requests"):
            return requests
        enabled_since = str(config.get("enabled_since") or "")
        return [request for request in requests if enabled_since and request["timestamp"] >= enabled_since]

    def run_once(self, *, force: bool = False, limit: int = 1) -> dict[str, Any]:
        config = self._config()
        result = {"enabled": bool(config["enabled"]), "dispatched": 0, "completed": 0, "failed": 0, "deferred": 0}
        if not config["enabled"] and not force:
            return result
        since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")
        used = self.store.review_dispatch_count_since(since)
        remaining = int(config["max_dispatches_per_hour"]) - used
        if remaining <= 0:
            result["deferred"] = 1
            result["reason"] = "hourly quota reached"
            return result
        recent = self.store.list_review_dispatches(limit=1)
        if recent and int(config["cooldown_seconds"]):
            last = datetime.fromisoformat(str(recent[0]["created_at"]))
            if datetime.now(timezone.utc) - last < timedelta(seconds=int(config["cooldown_seconds"])):
                result["deferred"] = 1
                result["reason"] = "reviewer cooldown active"
                return result
        dispatch_limit = min(max(1, limit), remaining)
        if int(config["cooldown_seconds"]):
            dispatch_limit = 1
        for request in self._eligible_requests(config, max(dispatch_limit * 4, 20)):
            if result["dispatched"] >= dispatch_limit:
                break
            payload = request.get("payload") if isinstance(request.get("payload"), dict) else {}
            reviewer = str(payload.get("reviewer_agent") or "")
            if reviewer != self.backend.name:
                self.store.post_event(
                    event_type="peer_review_deferred",
                    agent_id="review_dispatcher",
                    task_id=request.get("task_id"),
                    summary=f"No automatic backend for reviewer {reviewer}",
                    payload={"request_event_id": request["id"], "reviewer_agent": reviewer},
                    source="review-dispatcher",
                    parent_event_id=request["id"],
                    dedupe_key=f"review-deferred:unsupported:{request['id']}:{reviewer}",
                )
                result["deferred"] += 1
                continue
            claim = self.store.claim_review_dispatch(request["id"], backend=self.backend.name)
            if not claim["claimed"]:
                continue
            dispatch = claim["dispatch"]
            result["dispatched"] += 1
            self.store.post_event(
                event_type="peer_review_dispatched",
                agent_id="review_dispatcher",
                task_id=dispatch["task_id"],
                summary=f"Dispatched {reviewer} review",
                payload={"dispatch_id": dispatch["id"], "alert_id": dispatch["alert_id"], "backend": self.backend.name},
                source="review-dispatcher",
                parent_event_id=request["id"],
                dedupe_key=f"review-dispatched:{dispatch['id']}",
            )
            try:
                packet = build_review_packet(self.store, request, config)
                verdict, usage = self.backend.review(packet, config)
                completed = self.store.complete_review_dispatch(dispatch["id"], verdict=verdict, usage=usage)
                self.store.post_event(
                    event_type="peer_review_completed",
                    agent_id=reviewer,
                    task_id=dispatch["task_id"],
                    summary=f"{reviewer} verdict: {verdict['verdict']}",
                    payload={
                        "dispatch_id": dispatch["id"],
                        "alert_id": dispatch["alert_id"],
                        "verdict": verdict,
                        "usage": usage,
                        "alert_resolved": False,
                    },
                    source="review-dispatcher",
                    parent_event_id=request["id"],
                    dedupe_key=f"review-completed:{dispatch['id']}",
                )
                result["completed"] += 1
                result["last_dispatch"] = completed
            except Exception as exc:
                failed = self.store.fail_review_dispatch(dispatch["id"], str(exc))
                self.store.post_event(
                    event_type="peer_review_failed",
                    agent_id="review_dispatcher",
                    task_id=dispatch["task_id"],
                    summary=f"{reviewer} review failed",
                    payload={"dispatch_id": dispatch["id"], "alert_id": dispatch["alert_id"], "error": str(exc)[:4000]},
                    source="review-dispatcher",
                    parent_event_id=request["id"],
                    dedupe_key=f"review-failed:{dispatch['id']}",
                )
                result["failed"] += 1
                result["last_dispatch"] = failed
        return result

    def run(self) -> None:
        while not self.stop_event.is_set():
            try:
                self.run_once()
            except Exception as exc:
                self.store.post_event(
                    event_type="review_dispatcher_error",
                    agent_id="review_dispatcher",
                    task_id=None,
                    summary="Reviewer dispatcher scan failed",
                    payload={"error": str(exc)},
                    source="review-dispatcher",
                    dedupe_key=f"review-dispatcher-error:{stable_hash(str(exc))}",
                )
            config = self._config()
            self.stop_event.wait(int(config["poll_interval_seconds"]))

    def stop(self) -> None:
        self.stop_event.set()


def start_reviewer_thread(dispatcher: ReviewerDispatcher) -> threading.Thread:
    thread = threading.Thread(target=dispatcher.run, name="shared-reasoning-reviewer", daemon=True)
    thread.start()
    return thread
