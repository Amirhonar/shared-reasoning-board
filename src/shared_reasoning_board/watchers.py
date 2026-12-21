from __future__ import annotations

import json
import mimetypes
import re
import shutil
import threading
from pathlib import Path
from typing import Any

from .runtime_adapter import ingest_transcript, sanitize, stable_hash
from .storage import BoardStore


ANTIGRAVITY_ARTIFACT_NAMES = {
    "task.md": "Antigravity task list",
    "implementation_plan.md": "Antigravity implementation plan",
    "walkthrough.md": "Antigravity walkthrough",
    "codebase_analysis.md": "Antigravity codebase analysis",
}
CONVERSATION_ID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)


def default_antigravity_root() -> Path:
    return Path.home() / ".gemini" / "antigravity" / "brain"


class RuntimeWatcher:
    def __init__(self, store: BoardStore, *, antigravity_root: Path | None = None):
        self.store = store
        self.antigravity_root = (antigravity_root or default_antigravity_root()).resolve()
        self.stop_event = threading.Event()

    def stop(self) -> None:
        self.stop_event.set()

    def run(self, interval: float = 2.0) -> None:
        while not self.stop_event.is_set():
            try:
                self.scan_once()
            except Exception as exc:
                self.store.post_event(
                    event_type="runtime_watcher_error",
                    agent_id="runtime_watcher",
                    task_id=None,
                    summary="Runtime watcher scan failed",
                    payload={"error": str(exc)},
                    source="runtime-watcher",
                    dedupe_key=f"watcher-error:{stable_hash(str(exc))}",
                )
            self.stop_event.wait(interval)

    def scan_once(self) -> dict[str, Any]:
        result = {
            "transcripts": 0,
            "visible_outputs": 0,
            "visible_thinking": 0,
            "skipped_reasoning": 0,
            "artifacts": 0,
        }
        for binding in self.store.list_runtime_bindings(active_only=True):
            agent_id = str(binding["agent_id"])
            task_id = str(binding["task_id"])
            session_id = str(binding.get("session_id") or "")
            metadata = binding.get("metadata") or {}
            transcript = metadata.get("transcript_path") if isinstance(metadata, dict) else ""
            if agent_id in {"codex", "claude_code"} and isinstance(transcript, str) and transcript:
                stats = ingest_transcript(self.store, agent_id, Path(transcript), task_id, session_id)
                result["transcripts"] += 1
                result["visible_outputs"] += stats["visible_outputs"]
                result["visible_thinking"] += stats["visible_thinking"]
                result["skipped_reasoning"] += stats["skipped_reasoning"]
            elif agent_id == "antigravity":
                conversation_id = session_id or self._discover_conversation(str(binding["workspace"]))
                if not conversation_id:
                    continue
                if not session_id:
                    self.store.attach_runtime_session(
                        agent_id="antigravity",
                        workspace=str(binding["workspace"]),
                        session_id=conversation_id,
                        metadata={"capture": "brain-watcher"},
                    )
                stats = self._ingest_antigravity(task_id, conversation_id)
                for key in result:
                    result[key] += stats.get(key, 0)
        return result

    def discover_antigravity(self, limit: int = 20) -> list[dict[str, Any]]:
        if not self.antigravity_root.exists():
            return []
        conversations = []
        for directory in self.antigravity_root.iterdir():
            if not directory.is_dir() or not CONVERSATION_ID_RE.fullmatch(directory.name):
                continue
            transcript = directory / ".system_generated" / "logs" / "transcript.jsonl"
            artifacts = [name for name in ANTIGRAVITY_ARTIFACT_NAMES if (directory / name).exists()]
            latest = max(
                [path.stat().st_mtime for path in [transcript, *[directory / name for name in artifacts]] if path.exists()],
                default=directory.stat().st_mtime,
            )
            conversations.append(
                {
                    "conversation_id": directory.name,
                    "modified_at_epoch": latest,
                    "transcript_exists": transcript.exists(),
                    "artifacts": artifacts,
                }
            )
        return sorted(conversations, key=lambda item: item["modified_at_epoch"], reverse=True)[:limit]

    def _discover_conversation(self, workspace: str) -> str:
        workspace_variants = {
            workspace.casefold(),
            workspace.replace("\\", "/").casefold(),
            Path(workspace).name.casefold(),
        }
        for item in self.discover_antigravity(limit=50):
            conversation_id = str(item["conversation_id"])
            directory = self.antigravity_root / conversation_id
            candidates = [
                directory / "task.md",
                directory / "implementation_plan.md",
                directory / ".system_generated" / "logs" / "transcript.jsonl",
            ]
            for candidate in candidates:
                if not candidate.exists():
                    continue
                try:
                    sample = candidate.read_text(encoding="utf-8-sig", errors="replace")[:250000].casefold()
                except OSError:
                    continue
                if any(value and value in sample for value in workspace_variants):
                    return conversation_id
        return ""

    def _ingest_antigravity(self, task_id: str, conversation_id: str) -> dict[str, int]:
        directory = self.antigravity_root / conversation_id
        transcript = directory / ".system_generated" / "logs" / "transcript.jsonl"
        stats = {
            "transcripts": 0,
            "visible_outputs": 0,
            "visible_thinking": 0,
            "skipped_reasoning": 0,
            "artifacts": 0,
        }
        if transcript.exists():
            transcript_stats = self._tail_antigravity_transcript(task_id, conversation_id, transcript)
            stats.update(transcript_stats)
            stats["transcripts"] = 1
        for name, label in ANTIGRAVITY_ARTIFACT_NAMES.items():
            source = directory / name
            if not source.exists():
                continue
            fingerprint = stable_hash(
                {
                    "path": str(source),
                    "size": source.stat().st_size,
                    "mtime": source.stat().st_mtime_ns,
                }
            )
            dedupe_key = f"antigravity-artifact:{conversation_id}:{name}:{fingerprint}"
            destination = (
                self.store.paths.artifact_dir
                / task_id
                / "external"
                / "antigravity"
                / conversation_id
                / name
            )
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            relative = str(destination.relative_to(self.store.paths.root))
            event = self.store.post_event(
                event_type="artifact_observed",
                agent_id="antigravity",
                task_id=task_id,
                summary=label,
                payload={
                    "conversation_id": conversation_id,
                    "artifact_name": name,
                    "artifact_path": relative,
                    "source_path": str(source),
                    "capture": "automatic-read-only-watcher",
                },
                source="antigravity-watcher",
                dedupe_key=dedupe_key,
            )
            self.store.record_artifact(
                task_id=task_id,
                event_id=event["id"],
                path=relative,
                media_type=mimetypes.guess_type(name)[0] or "text/markdown",
                summary=label,
            )
            stats["artifacts"] += 1
        return stats

    def _tail_antigravity_transcript(
        self,
        task_id: str,
        conversation_id: str,
        transcript: Path,
    ) -> dict[str, int]:
        source_id = f"transcript:antigravity:{transcript.resolve()}"
        cursor = self.store.get_cursor(source_id)
        offset = int(cursor["cursor"]) if cursor and str(cursor.get("cursor", "")).isdigit() else 0
        if transcript.stat().st_size < offset:
            offset = 0
        visible_outputs = 0
        visible_thinking = 0
        skipped_reasoning = 0
        with transcript.open("r", encoding="utf-8-sig", errors="replace") as handle:
            handle.seek(offset)
            for raw_line in handle:
                try:
                    item = json.loads(raw_line)
                except json.JSONDecodeError:
                    continue
                item_type = str(item.get("type") or "UNKNOWN")
                step_index = item.get("step_index", "")
                thinking = item.get("thinking")
                if item_type == "PLANNER_RESPONSE" and isinstance(thinking, str) and thinking.strip():
                    thought_text = thinking.strip()
                    event = self.store.post_event(
                        event_type="agent_visible_thinking",
                        agent_id="antigravity",
                        task_id=task_id,
                        summary="Visible Antigravity thinking",
                        payload={
                            "text": sanitize(thought_text),
                            "conversation_id": conversation_id,
                            "step_index": step_index,
                            "source_surface": "antigravity-planner-visible-thinking",
                            "private_chain_of_thought": False,
                            "visibility_basis": "Antigravity high-verbosity PLANNER_RESPONSE thinking display",
                        },
                        source="antigravity-watcher",
                        dedupe_key=f"ag-thinking:{conversation_id}:{step_index}:{stable_hash(thought_text)}",
                    )
                    from .supervision import SupervisionEngine

                    SupervisionEngine(self.store).analyze_event(event)
                    visible_thinking += 1
                elif "thinking" in item:
                    skipped_reasoning += 1
                if item_type == "USER_INPUT" and isinstance(item.get("content"), str):
                    prompt = item["content"].strip()
                    if prompt:
                        self.store.post_event(
                            event_type="user_prompt_received",
                            agent_id="human",
                            task_id=task_id,
                            summary="Prompt submitted to Antigravity",
                            payload={"prompt": sanitize(prompt), "conversation_id": conversation_id},
                            source="antigravity-watcher",
                            dedupe_key=f"ag-prompt:{conversation_id}:{step_index}:{stable_hash(prompt)}",
                        )
                content = item.get("content")
                if item_type == "PLANNER_RESPONSE" and isinstance(content, str) and content.strip():
                    text = content.strip()
                    self.store.post_event(
                        event_type="agent_visible_output",
                        agent_id="antigravity",
                        task_id=task_id,
                        summary="Visible Antigravity planner output",
                        payload={
                            "text": sanitize(text),
                            "conversation_id": conversation_id,
                            "source_surface": "antigravity-transcript",
                            "private_chain_of_thought": False,
                        },
                        source="antigravity-watcher",
                        dedupe_key=f"ag-visible:{conversation_id}:{step_index}:{stable_hash(text)}",
                    )
                    visible_outputs += 1
                tool_calls = item.get("tool_calls")
                if tool_calls:
                    self.store.post_event(
                        event_type="tool_call_observed",
                        agent_id="antigravity",
                        task_id=task_id,
                        summary=f"Antigravity planner requested tools at step {step_index}",
                        payload={
                            "conversation_id": conversation_id,
                            "step_index": step_index,
                            "tool_calls": sanitize(tool_calls),
                            "control": "observed-after-product-publication",
                        },
                        source="antigravity-watcher",
                        dedupe_key=f"ag-tools:{conversation_id}:{step_index}:{stable_hash(tool_calls)}",
                    )
                elif item_type not in {"CONVERSATION_HISTORY", "PLANNER_RESPONSE", "USER_INPUT"}:
                    self.store.post_event(
                        event_type="tool_result_observed",
                        agent_id="antigravity",
                        task_id=task_id,
                        summary=f"Antigravity {item_type}",
                        payload={
                            "conversation_id": conversation_id,
                            "step_index": step_index,
                            "type": item_type,
                            "status": item.get("status", ""),
                            "content_chars": len(content) if isinstance(content, str) else 0,
                        },
                        source="antigravity-watcher",
                        dedupe_key=f"ag-result:{conversation_id}:{step_index}:{item_type}",
                    )
            new_offset = handle.tell()
        self.store.set_cursor(source_id, str(new_offset), fingerprint=str(transcript.stat().st_mtime_ns))
        if skipped_reasoning:
            self.store.post_event(
                event_type="reasoning_fields_excluded",
                agent_id="runtime_watcher",
                task_id=task_id,
                summary="Antigravity internal reasoning fields were excluded",
                payload={
                    "conversation_id": conversation_id,
                    "excluded_count": skipped_reasoning,
                    "policy": "Do not copy raw thinking fields; use visible output and public summaries.",
                },
                source="antigravity-watcher",
                dedupe_key=f"ag-excluded:{conversation_id}:{new_offset}:{skipped_reasoning}",
            )
        return {
            "transcripts": 1,
            "visible_outputs": visible_outputs,
            "visible_thinking": visible_thinking,
            "skipped_reasoning": skipped_reasoning,
            "artifacts": 0,
        }

    def ingest_antigravity_transcript(
        self,
        *,
        task_id: str,
        conversation_id: str,
        transcript: Path,
    ) -> dict[str, int]:
        path = transcript.resolve()
        if not path.exists() or not path.is_file():
            return {
                "transcripts": 0,
                "visible_outputs": 0,
                "visible_thinking": 0,
                "skipped_reasoning": 0,
                "artifacts": 0,
            }
        return self._tail_antigravity_transcript(task_id, conversation_id, path)


def start_watcher_thread(watcher: RuntimeWatcher, interval: float = 2.0) -> threading.Thread:
    thread = threading.Thread(target=watcher.run, args=(interval,), name="shared-reasoning-watcher", daemon=True)
    thread.start()
    return thread
