from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator


SCHEMA_VERSION = 4


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@dataclass(frozen=True)
class BoardPaths:
    db_path: Path

    @property
    def root(self) -> Path:
        return self.db_path.parent.parent if self.db_path.parent.name == ".board" else self.db_path.parent

    @property
    def artifact_dir(self) -> Path:
        return self.root / "artifacts"


class BoardStore:
    def __init__(self, db_path: Path):
        self.paths = BoardPaths(db_path=Path(db_path).resolve())

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.paths.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 15000")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init(self) -> None:
        self.paths.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.paths.artifact_dir.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agents (
                    id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'agent',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'open',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY,
                    timestamp TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    task_id TEXT,
                    event_type TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    source TEXT NOT NULL DEFAULT 'manual',
                    confidence TEXT NOT NULL DEFAULT '',
                    parent_event_id TEXT,
                    FOREIGN KEY(task_id) REFERENCES tasks(id),
                    FOREIGN KEY(parent_event_id) REFERENCES events(id)
                );

                CREATE TABLE IF NOT EXISTS approvals (
                    id TEXT PRIMARY KEY,
                    task_id TEXT,
                    event_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    reason TEXT NOT NULL DEFAULT '',
                    decided_by TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    decided_at TEXT,
                    FOREIGN KEY(task_id) REFERENCES tasks(id),
                    FOREIGN KEY(event_id) REFERENCES events(id)
                );

                CREATE TABLE IF NOT EXISTS artifacts (
                    id TEXT PRIMARY KEY,
                    task_id TEXT,
                    event_id TEXT,
                    path TEXT NOT NULL,
                    media_type TEXT NOT NULL DEFAULT 'text/plain',
                    summary TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(task_id) REFERENCES tasks(id),
                    FOREIGN KEY(event_id) REFERENCES events(id)
                );

                CREATE TABLE IF NOT EXISTS runtime_bindings (
                    id TEXT PRIMARY KEY,
                    agent_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    workspace TEXT NOT NULL,
                    session_id TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    FOREIGN KEY(agent_id) REFERENCES agents(id),
                    FOREIGN KEY(task_id) REFERENCES tasks(id)
                );

                CREATE TABLE IF NOT EXISTS resource_locks (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    resource TEXT NOT NULL,
                    mode TEXT NOT NULL DEFAULT 'write',
                    status TEXT NOT NULL DEFAULT 'active',
                    reason TEXT NOT NULL DEFAULT '',
                    acquired_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    released_at TEXT,
                    FOREIGN KEY(task_id) REFERENCES tasks(id),
                    FOREIGN KEY(agent_id) REFERENCES agents(id)
                );

                CREATE TABLE IF NOT EXISTS ingestion_cursors (
                    source_id TEXT PRIMARY KEY,
                    cursor TEXT NOT NULL DEFAULT '',
                    fingerprint TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS event_dedupe (
                    dedupe_key TEXT PRIMARY KEY,
                    event_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(event_id) REFERENCES events(id)
                );

                CREATE TABLE IF NOT EXISTS decisions (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    event_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    rationale TEXT NOT NULL DEFAULT '',
                    options_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(task_id) REFERENCES tasks(id),
                    FOREIGN KEY(agent_id) REFERENCES agents(id),
                    FOREIGN KEY(event_id) REFERENCES events(id)
                );

                CREATE TABLE IF NOT EXISTS verifications (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    event_id TEXT NOT NULL,
                    target_event_id TEXT,
                    result TEXT NOT NULL,
                    method TEXT NOT NULL DEFAULT '',
                    evidence_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(task_id) REFERENCES tasks(id),
                    FOREIGN KEY(agent_id) REFERENCES agents(id),
                    FOREIGN KEY(event_id) REFERENCES events(id),
                    FOREIGN KEY(target_event_id) REFERENCES events(id)
                );

                CREATE TABLE IF NOT EXISTS supervision_policies (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    mode TEXT NOT NULL DEFAULT 'warn',
                    target_agent TEXT NOT NULL DEFAULT '',
                    session_id TEXT NOT NULL DEFAULT '',
                    allowed_resources_json TEXT NOT NULL DEFAULT '[]',
                    denied_resources_json TEXT NOT NULL DEFAULT '[]',
                    prohibited_patterns_json TEXT NOT NULL DEFAULT '[]',
                    reviewer_agent TEXT NOT NULL DEFAULT '',
                    created_by TEXT NOT NULL DEFAULT 'human',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(task_id) REFERENCES tasks(id)
                );

                CREATE TABLE IF NOT EXISTS supervision_alerts (
                    id TEXT PRIMARY KEY,
                    policy_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    source_event_id TEXT,
                    alert_event_id TEXT NOT NULL,
                    target_agent TEXT NOT NULL,
                    session_id TEXT NOT NULL DEFAULT '',
                    severity TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open',
                    reason TEXT NOT NULL,
                    evidence_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    resolved_at TEXT,
                    resolved_by TEXT NOT NULL DEFAULT '',
                    resolution TEXT NOT NULL DEFAULT '',
                    FOREIGN KEY(policy_id) REFERENCES supervision_policies(id),
                    FOREIGN KEY(task_id) REFERENCES tasks(id),
                    FOREIGN KEY(source_event_id) REFERENCES events(id),
                    FOREIGN KEY(alert_event_id) REFERENCES events(id)
                );

                CREATE TABLE IF NOT EXISTS review_dispatches (
                    id TEXT PRIMARY KEY,
                    request_event_id TEXT NOT NULL UNIQUE,
                    alert_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    reviewer_agent TEXT NOT NULL,
                    target_agent TEXT NOT NULL,
                    backend TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'running',
                    attempt INTEGER NOT NULL DEFAULT 1,
                    verdict_json TEXT NOT NULL DEFAULT '{}',
                    usage_json TEXT NOT NULL DEFAULT '{}',
                    error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    FOREIGN KEY(request_event_id) REFERENCES events(id),
                    FOREIGN KEY(alert_id) REFERENCES supervision_alerts(id),
                    FOREIGN KEY(task_id) REFERENCES tasks(id),
                    FOREIGN KEY(reviewer_agent) REFERENCES agents(id)
                );

                CREATE INDEX IF NOT EXISTS idx_events_task_time ON events(task_id, timestamp);
                CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals(status, created_at);
                CREATE INDEX IF NOT EXISTS idx_bindings_lookup ON runtime_bindings(agent_id, workspace, status);
                CREATE INDEX IF NOT EXISTS idx_bindings_session ON runtime_bindings(agent_id, session_id, status);
                CREATE INDEX IF NOT EXISTS idx_locks_resource ON resource_locks(resource, status, expires_at);
                CREATE INDEX IF NOT EXISTS idx_supervision_policy_task ON supervision_policies(task_id, status);
                CREATE INDEX IF NOT EXISTS idx_supervision_alert_task ON supervision_alerts(task_id, status, created_at);
                CREATE INDEX IF NOT EXISTS idx_review_dispatch_status ON review_dispatches(status, created_at);
                CREATE INDEX IF NOT EXISTS idx_review_dispatch_alert ON review_dispatches(alert_id, created_at);
                """
            )
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
                ("schema_version", str(SCHEMA_VERSION)),
            )
            now = utc_now()
            conn.executemany(
                """
                INSERT INTO agents(id, display_name, kind, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO NOTHING
                """,
                [
                    ("codex", "Codex", "coding_agent", now),
                    ("claude_code", "Claude Code", "coding_agent", now),
                    ("antigravity", "Antigravity", "coding_agent", now),
                    ("gatekeeper", "Gatekeeper", "system", now),
                    ("human", "Human", "human", now),
                    ("runtime_watcher", "Runtime Watcher", "system", now),
                    ("review_dispatcher", "Review Dispatcher", "system", now),
                ],
            )

    def ensure_agent(self, agent_id: str, display_name: str | None = None, kind: str = "agent") -> None:
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO agents(id, display_name, kind, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO NOTHING
                """,
                (agent_id, display_name or agent_id, kind, now),
            )

    def create_task(self, title: str, description: str = "") -> dict[str, Any]:
        now = utc_now()
        task_id = new_id("task")
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO tasks(id, title, description, status, created_at, updated_at)
                VALUES (?, ?, ?, 'open', ?, ?)
                """,
                (task_id, title, description, now, now),
            )
        return self.get_task(task_id)

    def get_task(self, task_id: str) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise KeyError(f"Task not found: {task_id}")
        return dict(row)

    def list_tasks(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM tasks ORDER BY created_at DESC").fetchall()
        return [dict(row) for row in rows]

    def post_event(
        self,
        *,
        event_type: str,
        agent_id: str,
        task_id: str | None,
        summary: str,
        payload: dict[str, Any],
        source: str = "manual",
        confidence: str = "",
        parent_event_id: str | None = None,
        dedupe_key: str | None = None,
    ) -> dict[str, Any]:
        self.ensure_agent(agent_id)
        if task_id:
            self.get_task(task_id)
        now = utc_now()
        event_id = new_id("evt")
        payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        with self.connect() as conn:
            if dedupe_key:
                existing = conn.execute(
                    "SELECT event_id FROM event_dedupe WHERE dedupe_key = ?",
                    (dedupe_key,),
                ).fetchone()
                if existing is not None:
                    return self.get_event(str(existing["event_id"]))
            conn.execute(
                """
                INSERT INTO events(id, timestamp, agent_id, task_id, event_type, summary,
                                   payload_json, source, confidence, parent_event_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (event_id, now, agent_id, task_id, event_type, summary, payload_json, source, confidence, parent_event_id),
            )
            if event_type == "intent_to_act" and payload.get("requires_approval", False):
                conn.execute(
                    """
                    INSERT INTO approvals(id, task_id, event_id, status, created_at)
                    VALUES (?, ?, ?, 'pending', ?)
                    """,
                    (new_id("appr"), task_id, event_id, now),
                )
            if dedupe_key:
                conn.execute(
                    "INSERT INTO event_dedupe(dedupe_key, event_id, created_at) VALUES (?, ?, ?)",
                    (dedupe_key, event_id, now),
                )
        return self.get_event(event_id)

    def get_event(self, event_id: str) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        if row is None:
            raise KeyError(f"Event not found: {event_id}")
        return self._decode_event(row)

    def list_events(self, task_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if task_id:
                rows = conn.execute(
                    "SELECT * FROM events WHERE task_id = ? ORDER BY timestamp ASC, rowid ASC LIMIT ?",
                    (task_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM events ORDER BY timestamp DESC, rowid DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._decode_event(row) for row in rows]

    def list_recent_task_events(self, task_id: str, limit: int = 100, *, coordination_only: bool = False) -> list[dict[str, Any]]:
        """Return the newest window in chronological order, including tied timestamps."""
        query = "SELECT * FROM events WHERE task_id = ?"
        if coordination_only:
            query += """ AND (event_type GLOB 'public_*' OR event_type IN (
                'agent_handoff', 'task_brief', 'decision_recorded', 'verification_reported',
                'supervision_alert', 'supervision_response'))"""
        query += " ORDER BY timestamp DESC, rowid DESC LIMIT ?"
        with self.connect() as conn:
            rows = conn.execute(query, (task_id, limit)).fetchall()
        return [self._decode_event(row) for row in reversed(rows)]

    def list_events_since(self, after_rowid: int = 0, limit: int = 200) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT rowid AS stream_rowid, * FROM events WHERE rowid > ? ORDER BY rowid ASC LIMIT ?",
                (after_rowid, limit),
            ).fetchall()
        return [self._decode_event(row) for row in rows]

    def list_approvals(self, status: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM approvals"
        params: tuple[Any, ...] = ()
        if status:
            query += " WHERE status = ?"
            params = (status,)
        query += " ORDER BY created_at DESC"
        with self.connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def get_approval(self, approval_id: str) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
        if row is None:
            raise KeyError(f"Approval not found: {approval_id}")
        return dict(row)

    def decide_approval(self, approval_id: str, status: str, reason: str, decided_by: str = "human") -> dict[str, Any]:
        if status not in {"approved", "rejected"}:
            raise ValueError("approval status must be approved or rejected")
        now = utc_now()
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
            if row is None:
                raise KeyError(f"Approval not found: {approval_id}")
            conn.execute(
                """
                UPDATE approvals
                SET status = ?, reason = ?, decided_by = ?, decided_at = ?
                WHERE id = ?
                """,
                (status, reason, decided_by, now, approval_id),
            )
            updated = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
        return dict(updated)



    def record_artifact(
        self,
        *,
        task_id: str | None,
        event_id: str | None,
        path: str,
        media_type: str = "text/plain",
        summary: str = "",
    ) -> dict[str, Any]:
        if task_id:
            self.get_task(task_id)
        if event_id:
            self.get_event(event_id)
        now = utc_now()
        with self.connect() as conn:
            existing = conn.execute(
                """
                SELECT * FROM artifacts
                WHERE task_id IS ? AND event_id IS ? AND path = ?
                ORDER BY rowid DESC LIMIT 1
                """,
                (task_id, event_id, path),
            ).fetchone()
            if existing is not None:
                return dict(existing)
            artifact_id = new_id("art")
            conn.execute(
                """
                INSERT INTO artifacts(id, task_id, event_id, path, media_type, summary, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (artifact_id, task_id, event_id, path, media_type, summary, now),
            )
            row = conn.execute("SELECT * FROM artifacts WHERE id = ?", (artifact_id,)).fetchone()
        return dict(row)

    def list_artifacts(self, task_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        query = "SELECT * FROM artifacts"
        params: tuple[Any, ...] = ()
        if task_id:
            self.get_task(task_id)
            query += " WHERE task_id = ?"
            params = (task_id,)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        params = (*params, limit)
        with self.connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def bind_runtime(
        self,
        *,
        agent_id: str,
        task_id: str,
        workspace: str,
        session_id: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.ensure_agent(agent_id)
        self.get_task(task_id)
        normalized_workspace = str(Path(workspace).resolve())
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE runtime_bindings
                SET status = 'superseded', last_seen_at = ?
                WHERE agent_id = ? AND workspace = ? AND session_id = ? AND status = 'active'
                """,
                (now, agent_id, normalized_workspace, session_id),
            )
            binding_id = new_id("bind")
            conn.execute(
                """
                INSERT INTO runtime_bindings(
                    id, agent_id, task_id, workspace, session_id, status,
                    metadata_json, created_at, last_seen_at
                ) VALUES (?, ?, ?, ?, ?, 'active', ?, ?, ?)
                """,
                (
                    binding_id,
                    agent_id,
                    task_id,
                    normalized_workspace,
                    session_id,
                    json.dumps(metadata or {}, sort_keys=True, separators=(",", ":")),
                    now,
                    now,
                ),
            )
        return self.get_runtime_binding(binding_id)

    def get_runtime_binding(self, binding_id: str) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM runtime_bindings WHERE id = ?", (binding_id,)).fetchone()
        if row is None:
            raise KeyError(f"Runtime binding not found: {binding_id}")
        return self._decode_json_row(row, "metadata_json", "metadata")

    def resolve_runtime_binding(
        self,
        *,
        agent_id: str,
        workspace: str,
        session_id: str = "",
    ) -> dict[str, Any] | None:
        normalized_workspace = str(Path(workspace).resolve())
        with self.connect() as conn:
            if session_id:
                row = conn.execute(
                    """
                    SELECT * FROM runtime_bindings
                    WHERE agent_id = ? AND session_id = ? AND status = 'active'
                    ORDER BY last_seen_at DESC, rowid DESC LIMIT 1
                    """,
                    (agent_id, session_id),
                ).fetchone()
                if row is not None:
                    conn.execute(
                        "UPDATE runtime_bindings SET last_seen_at = ? WHERE id = ?",
                        (utc_now(), row["id"]),
                    )
                    return self._decode_json_row(row, "metadata_json", "metadata")
            rows = conn.execute(
                """
                SELECT * FROM runtime_bindings
                WHERE agent_id = ? AND session_id = '' AND status = 'active'
                ORDER BY last_seen_at DESC, rowid DESC
                """,
                (agent_id,),
            ).fetchall()
        workspace_key = normalized_workspace.casefold()
        matches = []
        for row in rows:
            root = str(row["workspace"])
            root_key = root.casefold().rstrip("\\/")
            if workspace_key == root_key or workspace_key.startswith(root_key + "\\") or workspace_key.startswith(root_key + "/"):
                matches.append(row)
        if not matches:
            return None
        selected = max(matches, key=lambda item: len(str(item["workspace"])))
        return self._decode_json_row(selected, "metadata_json", "metadata")

    def attach_runtime_session(
        self,
        *,
        agent_id: str,
        workspace: str,
        session_id: str,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        existing = self.resolve_runtime_binding(agent_id=agent_id, workspace=workspace, session_id=session_id)
        if existing and existing.get("session_id") == session_id:
            return existing
        workspace_binding = self.resolve_runtime_binding(agent_id=agent_id, workspace=workspace)
        if workspace_binding is None:
            return None
        return self.bind_runtime(
            agent_id=agent_id,
            task_id=str(workspace_binding["task_id"]),
            workspace=workspace,
            session_id=session_id,
            metadata=metadata,
        )

    def list_runtime_bindings(self, *, active_only: bool = True) -> list[dict[str, Any]]:
        query = "SELECT * FROM runtime_bindings"
        if active_only:
            query += " WHERE status = 'active'"
        query += " ORDER BY last_seen_at DESC, rowid DESC"
        with self.connect() as conn:
            rows = conn.execute(query).fetchall()
        return [self._decode_json_row(row, "metadata_json", "metadata") for row in rows]

    def get_cursor(self, source_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM ingestion_cursors WHERE source_id = ?", (source_id,)).fetchone()
        return dict(row) if row is not None else None

    def set_cursor(self, source_id: str, cursor: str, fingerprint: str = "") -> dict[str, Any]:
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO ingestion_cursors(source_id, cursor, fingerprint, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    cursor = excluded.cursor,
                    fingerprint = excluded.fingerprint,
                    updated_at = excluded.updated_at
                """,
                (source_id, cursor, fingerprint, now),
            )
        return self.get_cursor(source_id) or {}

    def ensure_action_intent(
        self,
        *,
        task_id: str,
        agent_id: str,
        action_type: str,
        action_key: str,
        summary: str,
        payload: dict[str, Any],
        source: str,
    ) -> dict[str, Any]:
        existing = self.find_action_intent(task_id, action_type, action_key)
        if existing and existing.get("approval_status") in {"pending", "approved", "rejected"}:
            return existing
        event = self.post_event(
            event_type="intent_to_act",
            agent_id=agent_id,
            task_id=task_id,
            summary=summary,
            payload={
                **payload,
                "action_type": action_type,
                "action_key": action_key,
                "requires_approval": True,
            },
            source=source,
            dedupe_key=f"intent:{task_id}:{agent_id}:{action_type}:{action_key}",
        )
        return self.find_action_intent(task_id, action_type, action_key) or {"event": event}

    def find_action_intent(self, task_id: str, action_type: str, action_key: str) -> dict[str, Any] | None:
        self.get_task(task_id)
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT e.*, a.id AS approval_id, a.status AS approval_status,
                       a.reason AS approval_reason, a.decided_by, a.decided_at
                FROM events e
                LEFT JOIN approvals a ON a.event_id = e.id
                WHERE e.task_id = ? AND e.event_type = 'intent_to_act'
                ORDER BY e.timestamp DESC, e.rowid DESC
                """,
                (task_id,),
            ).fetchall()
        for row in rows:
            event = self._decode_event(row)
            payload = event["payload"]
            if payload.get("action_type") == action_type and payload.get("action_key") == action_key:
                return {
                    "event": event,
                    "event_id": event["id"],
                    "approval_id": row["approval_id"],
                    "approval_status": row["approval_status"],
                    "approval_reason": row["approval_reason"] or "",
                    "decided_by": row["decided_by"] or "",
                    "decided_at": row["decided_at"] or "",
                }
        return None

    def check_action(self, task_id: str, action_type: str, action_key: str) -> dict[str, Any]:
        intent = self.find_action_intent(task_id, action_type, action_key)
        if intent is None:
            return {
                "allowed": False,
                "decision": "blocked",
                "reason": "No matching intent exists for this exact action.",
            }
        status = intent.get("approval_status")
        if status == "approved":
            return {"allowed": True, "decision": "approved", "matched_intent": intent}
        if status == "rejected":
            return {"allowed": False, "decision": "rejected", "matched_intent": intent}
        return {"allowed": False, "decision": "needs_human_review", "matched_intent": intent}

    def acquire_lock(
        self,
        *,
        task_id: str,
        agent_id: str,
        resource: str,
        mode: str = "write",
        lease_seconds: int = 900,
        reason: str = "",
    ) -> dict[str, Any]:
        self.get_task(task_id)
        self.ensure_agent(agent_id)
        if mode not in {"read", "write"}:
            raise ValueError("lock mode must be read or write")
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat(timespec="seconds")
        expires_at = (now_dt + timedelta(seconds=max(30, lease_seconds))).isoformat(timespec="seconds")
        normalized = resource.replace("\\", "/").rstrip("/").casefold()
        with self.connect() as conn:
            conn.execute(
                "UPDATE resource_locks SET status = 'expired' WHERE status = 'active' AND expires_at <= ?",
                (now,),
            )
            rows = conn.execute("SELECT * FROM resource_locks WHERE status = 'active'").fetchall()
            for row in rows:
                other = str(row["resource"])
                overlaps = normalized == other or normalized.startswith(other + "/") or other.startswith(normalized + "/")
                incompatible = mode == "write" or row["mode"] == "write"
                same_owner = row["task_id"] == task_id and row["agent_id"] == agent_id
                if overlaps and incompatible and not same_owner:
                    return {"acquired": False, "decision": "conflict", "conflicting_lock": dict(row)}
            existing = conn.execute(
                """
                SELECT * FROM resource_locks
                WHERE task_id = ? AND agent_id = ? AND resource = ? AND status = 'active'
                ORDER BY rowid DESC LIMIT 1
                """,
                (task_id, agent_id, normalized),
            ).fetchone()
            if existing is not None:
                conn.execute(
                    "UPDATE resource_locks SET expires_at = ?, reason = ? WHERE id = ?",
                    (expires_at, reason, existing["id"]),
                )
                lock_id = str(existing["id"])
            else:
                lock_id = new_id("lock")
                conn.execute(
                    """
                    INSERT INTO resource_locks(
                        id, task_id, agent_id, resource, mode, status, reason, acquired_at, expires_at
                    ) VALUES (?, ?, ?, ?, ?, 'active', ?, ?, ?)
                    """,
                    (lock_id, task_id, agent_id, normalized, mode, reason, now, expires_at),
                )
        return {"acquired": True, "decision": "acquired", "lock": self.get_lock(lock_id)}

    def get_lock(self, lock_id: str) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM resource_locks WHERE id = ?", (lock_id,)).fetchone()
        if row is None:
            raise KeyError(f"Resource lock not found: {lock_id}")
        return dict(row)

    def list_locks(self, *, active_only: bool = True) -> list[dict[str, Any]]:
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                "UPDATE resource_locks SET status = 'expired' WHERE status = 'active' AND expires_at <= ?",
                (now,),
            )
            query = "SELECT * FROM resource_locks"
            if active_only:
                query += " WHERE status = 'active'"
            query += " ORDER BY acquired_at DESC, rowid DESC"
            rows = conn.execute(query).fetchall()
        return [dict(row) for row in rows]

    def release_lock(self, lock_id: str, *, agent_id: str | None = None) -> dict[str, Any]:
        lock = self.get_lock(lock_id)
        if agent_id and lock["agent_id"] != agent_id:
            raise ValueError("lock can only be released by its owning agent or a supervisor")
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                "UPDATE resource_locks SET status = 'released', released_at = ? WHERE id = ?",
                (now, lock_id),
            )
        return self.get_lock(lock_id)

    def record_decision(
        self,
        *,
        task_id: str,
        agent_id: str,
        status: str,
        summary: str,
        rationale: str = "",
        options: list[str] | None = None,
    ) -> dict[str, Any]:
        event = self.post_event(
            event_type="decision_recorded",
            agent_id=agent_id,
            task_id=task_id,
            summary=summary,
            payload={"status": status, "rationale": rationale, "options": options or []},
            source="coordination",
        )
        decision_id = new_id("dec")
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO decisions(id, task_id, agent_id, event_id, status, summary, rationale, options_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (decision_id, task_id, agent_id, event["id"], status, summary, rationale, json.dumps(options or []), utc_now()),
            )
            row = conn.execute("SELECT * FROM decisions WHERE id = ?", (decision_id,)).fetchone()
        return self._decode_json_row(row, "options_json", "options")

    def record_verification(
        self,
        *,
        task_id: str,
        agent_id: str,
        result: str,
        method: str = "",
        evidence: list[str] | None = None,
        target_event_id: str | None = None,
    ) -> dict[str, Any]:
        event = self.post_event(
            event_type="verification_reported",
            agent_id=agent_id,
            task_id=task_id,
            summary=f"Verification {result}",
            payload={"result": result, "method": method, "evidence": evidence or [], "target_event_id": target_event_id},
            source="coordination",
            parent_event_id=target_event_id,
        )
        verification_id = new_id("verify")
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO verifications(
                    id, task_id, agent_id, event_id, target_event_id, result, method, evidence_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    verification_id,
                    task_id,
                    agent_id,
                    event["id"],
                    target_event_id,
                    result,
                    method,
                    json.dumps(evidence or []),
                    utc_now(),
                ),
            )
            row = conn.execute("SELECT * FROM verifications WHERE id = ?", (verification_id,)).fetchone()
        return self._decode_json_row(row, "evidence_json", "evidence")

    def overview(self) -> dict[str, Any]:
        with self.connect() as conn:
            counts = {
                "tasks": conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0],
                "events": conn.execute("SELECT COUNT(*) FROM events").fetchone()[0],
                "pending_approvals": conn.execute("SELECT COUNT(*) FROM approvals WHERE status = 'pending'").fetchone()[0],
                "active_bindings": conn.execute("SELECT COUNT(*) FROM runtime_bindings WHERE status = 'active'").fetchone()[0],
                "active_locks": conn.execute("SELECT COUNT(*) FROM resource_locks WHERE status = 'active'").fetchone()[0],
                "artifacts": conn.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0],
                "open_supervision_alerts": conn.execute(
                    "SELECT COUNT(*) FROM supervision_alerts WHERE status = 'open'"
                ).fetchone()[0],
                "pending_peer_reviews": conn.execute(
                    "SELECT COUNT(*) FROM review_dispatches WHERE status IN ('queued', 'running')"
                ).fetchone()[0],
            }
        return {"schema_version": SCHEMA_VERSION, **counts}

    def create_supervision_policy(
        self,
        *,
        task_id: str,
        name: str,
        mode: str = "warn",
        target_agent: str = "",
        session_id: str = "",
        allowed_resources: list[str] | None = None,
        denied_resources: list[str] | None = None,
        prohibited_patterns: list[str] | None = None,
        reviewer_agent: str = "",
        created_by: str = "human",
    ) -> dict[str, Any]:
        self.get_task(task_id)
        if mode not in {"observe", "warn", "block"}:
            raise ValueError("supervision mode must be observe, warn, or block")
        if not name.strip():
            raise ValueError("supervision policy name is required")
        now = utc_now()
        policy_id = new_id("policy")
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO supervision_policies(
                    id, task_id, name, status, mode, target_agent, session_id,
                    allowed_resources_json, denied_resources_json, prohibited_patterns_json,
                    reviewer_agent, created_by, created_at, updated_at
                ) VALUES (?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    policy_id,
                    task_id,
                    name.strip(),
                    mode,
                    target_agent.strip(),
                    session_id.strip(),
                    json.dumps(allowed_resources or []),
                    json.dumps(denied_resources or []),
                    json.dumps(prohibited_patterns or []),
                    reviewer_agent.strip(),
                    created_by.strip() or "human",
                    now,
                    now,
                ),
            )
        return self.get_supervision_policy(policy_id)

    def get_supervision_policy(self, policy_id: str) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM supervision_policies WHERE id = ?", (policy_id,)).fetchone()
        if row is None:
            raise KeyError(f"Supervision policy not found: {policy_id}")
        result = self._decode_json_row(row, "allowed_resources_json", "allowed_resources")
        result["denied_resources"] = json.loads(result.pop("denied_resources_json"))
        result["prohibited_patterns"] = json.loads(result.pop("prohibited_patterns_json"))
        return result

    def list_supervision_policies(
        self,
        task_id: str | None = None,
        *,
        active_only: bool = False,
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if task_id:
            clauses.append("task_id = ?")
            params.append(task_id)
        if active_only:
            clauses.append("status = 'active'")
        query = "SELECT id FROM supervision_policies"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at DESC"
        with self.connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        return [self.get_supervision_policy(str(row["id"])) for row in rows]

    def set_supervision_policy_status(self, policy_id: str, status: str) -> dict[str, Any]:
        if status not in {"active", "paused", "archived"}:
            raise ValueError("policy status must be active, paused, or archived")
        self.get_supervision_policy(policy_id)
        with self.connect() as conn:
            conn.execute(
                "UPDATE supervision_policies SET status = ?, updated_at = ? WHERE id = ?",
                (status, utc_now(), policy_id),
            )
        return self.get_supervision_policy(policy_id)

    def create_supervision_alert(
        self,
        *,
        policy: dict[str, Any],
        target_agent: str,
        session_id: str,
        reason: str,
        evidence: dict[str, Any],
        source_event_id: str | None = None,
        dedupe_key: str = "",
    ) -> dict[str, Any]:
        existing = None
        if dedupe_key:
            with self.connect() as conn:
                row = conn.execute(
                    """
                    SELECT sa.id FROM supervision_alerts sa
                    JOIN events e ON e.id = sa.alert_event_id
                    JOIN event_dedupe d ON d.event_id = e.id
                    WHERE d.dedupe_key = ?
                    """,
                    (dedupe_key,),
                ).fetchone()
            if row is not None:
                existing = self.get_supervision_alert(str(row["id"]))
        if existing is not None:
            return existing
        alert_id = new_id("alert")
        severity = "block" if policy.get("mode") == "block" else "warning"
        event = self.post_event(
            event_type="supervision_alert",
            agent_id="supervisor",
            task_id=str(policy["task_id"]),
            summary=reason,
            payload={
                "alert_id": alert_id,
                "policy_id": policy["id"],
                "policy_name": policy["name"],
                "severity": severity,
                "target_agent": target_agent,
                "session_id": session_id,
                "evidence": evidence,
                "reviewer_agent": policy.get("reviewer_agent", ""),
            },
            source="supervision-engine",
            parent_event_id=source_event_id,
            dedupe_key=dedupe_key or None,
        )
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO supervision_alerts(
                    id, policy_id, task_id, source_event_id, alert_event_id,
                    target_agent, session_id, severity, status, reason, evidence_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?)
                """,
                (
                    alert_id,
                    policy["id"],
                    policy["task_id"],
                    source_event_id,
                    event["id"],
                    target_agent,
                    session_id,
                    severity,
                    reason,
                    json.dumps(evidence, sort_keys=True),
                    now,
                ),
            )
        return self.get_supervision_alert(alert_id)

    def get_supervision_alert(self, alert_id: str) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM supervision_alerts WHERE id = ?", (alert_id,)).fetchone()
        if row is None:
            raise KeyError(f"Supervision alert not found: {alert_id}")
        return self._decode_json_row(row, "evidence_json", "evidence")

    def list_supervision_alerts(
        self,
        task_id: str | None = None,
        *,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if task_id:
            clauses.append("task_id = ?")
            params.append(task_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        query = "SELECT id FROM supervision_alerts"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at DESC"
        with self.connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        return [self.get_supervision_alert(str(row["id"])) for row in rows]

    def open_blocking_supervision_alerts(
        self,
        *,
        task_id: str,
        agent_id: str,
        session_id: str = "",
    ) -> list[dict[str, Any]]:
        alerts = self.list_supervision_alerts(task_id, status="open")
        return [
            alert
            for alert in alerts
            if alert["severity"] == "block"
            and (not alert["target_agent"] or alert["target_agent"] == agent_id)
            and (not alert["session_id"] or alert["session_id"] == session_id)
        ]

    def resolve_supervision_alert(
        self,
        alert_id: str,
        *,
        status: str,
        resolved_by: str,
        resolution: str,
    ) -> dict[str, Any]:
        if status not in {"acknowledged", "resolved", "dismissed"}:
            raise ValueError("alert status must be acknowledged, resolved, or dismissed")
        alert = self.get_supervision_alert(alert_id)
        resolved_at = utc_now() if status in {"resolved", "dismissed"} else None
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE supervision_alerts
                SET status = ?, resolved_at = ?, resolved_by = ?, resolution = ?
                WHERE id = ?
                """,
                (status, resolved_at, resolved_by, resolution, alert_id),
            )
        self.post_event(
            event_type="supervision_alert_updated",
            agent_id=resolved_by or "human",
            task_id=alert["task_id"],
            summary=f"Supervision alert {status}",
            payload={"alert_id": alert_id, "status": status, "resolution": resolution},
            source="supervision-review",
            parent_event_id=alert["alert_event_id"],
        )
        return self.get_supervision_alert(alert_id)

    def list_pending_peer_review_requests(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT e.*
                FROM events e
                LEFT JOIN review_dispatches d ON d.request_event_id = e.id
                WHERE e.event_type = 'peer_review_requested' AND d.id IS NULL
                ORDER BY e.rowid ASC
                LIMIT ?
                """,
                (max(1, min(limit * 4, 400)),),
            ).fetchall()
        pending = []
        for row in rows:
            event = self._decode_event(row)
            alert_id = str(event.get("payload", {}).get("alert_id") or "")
            if not alert_id:
                continue
            try:
                alert = self.get_supervision_alert(alert_id)
            except KeyError:
                continue
            if alert["status"] != "open":
                continue
            pending.append(event)
            if len(pending) >= limit:
                break
        return pending

    def claim_review_dispatch(self, request_event_id: str, *, backend: str) -> dict[str, Any]:
        request = self.get_event(request_event_id)
        if request["event_type"] != "peer_review_requested":
            raise ValueError("review dispatch requires a peer_review_requested event")
        payload = request.get("payload") if isinstance(request.get("payload"), dict) else {}
        alert_id = str(payload.get("alert_id") or "")
        reviewer_agent = str(payload.get("reviewer_agent") or "")
        target_agent = str(payload.get("target_agent") or "")
        if not alert_id or not reviewer_agent or not request.get("task_id"):
            raise ValueError("review request is missing alert, reviewer, or task context")
        alert = self.get_supervision_alert(alert_id)
        if alert["status"] != "open":
            return {"claimed": False, "reason": "alert is no longer open", "dispatch": None}
        self.ensure_agent(reviewer_agent)
        dispatch_id = new_id("dispatch")
        now = utc_now()
        with self.connect() as conn:
            alert_row = conn.execute(
                "SELECT status FROM supervision_alerts WHERE id = ?",
                (alert_id,),
            ).fetchone()
            if alert_row is None or alert_row["status"] != "open":
                return {
                    "claimed": False,
                    "reason": "alert is no longer open",
                    "dispatch": None,
                }
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO review_dispatches(
                    id, request_event_id, alert_id, task_id, reviewer_agent, target_agent,
                    backend, status, attempt, created_at, started_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'running', 1, ?, ?)
                """,
                (
                    dispatch_id,
                    request_event_id,
                    alert_id,
                    request["task_id"],
                    reviewer_agent,
                    target_agent,
                    backend,
                    now,
                    now,
                ),
            )
            claimed = cursor.rowcount == 1
            row = conn.execute(
                "SELECT * FROM review_dispatches WHERE request_event_id = ?",
                (request_event_id,),
            ).fetchone()
        return {
            "claimed": claimed,
            "reason": "claimed" if claimed else "already claimed",
            "dispatch": self._decode_review_dispatch(row),
        }

    def complete_review_dispatch(
        self,
        dispatch_id: str,
        *,
        verdict: dict[str, Any],
        usage: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM review_dispatches WHERE id = ?", (dispatch_id,)).fetchone()
            if row is None:
                raise KeyError(f"Review dispatch not found: {dispatch_id}")
            conn.execute(
                """
                UPDATE review_dispatches
                SET status = 'completed', verdict_json = ?, usage_json = ?, error = '', finished_at = ?
                WHERE id = ?
                """,
                (json.dumps(verdict, sort_keys=True), json.dumps(usage or {}, sort_keys=True), now, dispatch_id),
            )
        return self.get_review_dispatch(dispatch_id)

    def fail_review_dispatch(self, dispatch_id: str, error: str) -> dict[str, Any]:
        now = utc_now()
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM review_dispatches WHERE id = ?", (dispatch_id,)).fetchone()
            if row is None:
                raise KeyError(f"Review dispatch not found: {dispatch_id}")
            conn.execute(
                "UPDATE review_dispatches SET status = 'failed', error = ?, finished_at = ? WHERE id = ?",
                (error[:4000], now, dispatch_id),
            )
        return self.get_review_dispatch(dispatch_id)

    def get_review_dispatch(self, dispatch_id: str) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM review_dispatches WHERE id = ?", (dispatch_id,)).fetchone()
        if row is None:
            raise KeyError(f"Review dispatch not found: {dispatch_id}")
        return self._decode_review_dispatch(row)

    def list_review_dispatches(
        self,
        *,
        task_id: str | None = None,
        alert_id: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if task_id:
            clauses.append("task_id = ?")
            params.append(task_id)
        if alert_id:
            clauses.append("alert_id = ?")
            params.append(alert_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        query = "SELECT * FROM review_dispatches"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        params.append(max(1, min(limit, 1000)))
        with self.connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        return [self._decode_review_dispatch(row) for row in rows]

    def latest_review_verdict(self, alert_id: str) -> dict[str, Any] | None:
        items = self.list_review_dispatches(alert_id=alert_id, status="completed", limit=1)
        return items[0] if items else None

    def review_dispatch_count_since(self, timestamp: str) -> int:
        with self.connect() as conn:
            return int(
                conn.execute(
                    "SELECT COUNT(*) FROM review_dispatches WHERE created_at >= ?",
                    (timestamp,),
                ).fetchone()[0]
            )

    def check_shell_command(self, task_id: str, command: str) -> dict[str, Any]:
        self.get_task(task_id)
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    e.*,
                    a.id AS approval_id,
                    a.status AS approval_status,
                    a.reason AS approval_reason,
                    a.decided_by AS approval_decided_by,
                    a.decided_at AS approval_decided_at
                FROM events e
                LEFT JOIN approvals a ON a.event_id = e.id
                WHERE e.task_id = ? AND e.event_type = 'intent_to_act'
                ORDER BY e.timestamp DESC, e.rowid DESC
                """,
                (task_id,),
            ).fetchall()

        matching_pending: list[dict[str, Any]] = []
        matching_rejected: list[dict[str, Any]] = []
        for row in rows:
            event = self._decode_event(row)
            payload = event["payload"]
            if payload.get("action_type") != "shell_command":
                continue
            if payload.get("command") != command:
                continue

            match = {
                "event_id": event["id"],
                "approval_id": row["approval_id"],
                "approval_status": row["approval_status"],
                "summary": event["summary"],
                "reason": payload.get("reason", ""),
                "approval_reason": row["approval_reason"] or "",
                "decided_by": row["approval_decided_by"] or "",
                "decided_at": row["approval_decided_at"] or "",
            }
            if row["approval_status"] == "approved":
                return {
                    "allowed": True,
                    "decision": "approved",
                    "task_id": task_id,
                    "command": command,
                    "matched_intent": match,
                }
            if row["approval_status"] == "pending":
                matching_pending.append(match)
            elif row["approval_status"] == "rejected":
                matching_rejected.append(match)

        if matching_pending:
            return {
                "allowed": False,
                "decision": "needs_human_review",
                "task_id": task_id,
                "command": command,
                "reason": "Matching intent_to_act exists, but approval is still pending.",
                "matched_intent": matching_pending[0],
            }

        if matching_rejected:
            return {
                "allowed": False,
                "decision": "rejected",
                "task_id": task_id,
                "command": command,
                "reason": "Matching intent_to_act exists, but approval was rejected.",
                "matched_intent": matching_rejected[0],
            }

        return {
            "allowed": False,
            "decision": "blocked",
            "task_id": task_id,
            "command": command,
            "reason": "No approved intent_to_act found for this exact shell command.",
        }

    def _decode_event(self, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json") or "{}")
        return item

    @staticmethod
    def _decode_review_dispatch(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["verdict"] = json.loads(item.pop("verdict_json") or "{}")
        item["usage"] = json.loads(item.pop("usage_json") or "{}")
        return item

    @staticmethod
    def _decode_json_row(row: sqlite3.Row, source_field: str, target_field: str) -> dict[str, Any]:
        item = dict(row)
        item[target_field] = json.loads(item.pop(source_field) or "{}")
        return item





