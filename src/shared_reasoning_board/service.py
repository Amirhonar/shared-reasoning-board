from __future__ import annotations

import argparse
import json
import mimetypes
import os
import shutil
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .review_dispatcher import ReviewerDispatcher, load_reviewer_config, start_reviewer_thread
from .storage import BoardStore
from .watchers import RuntimeWatcher, start_watcher_thread


def default_db_path() -> Path:
    return Path.cwd() / ".board" / "board.db"


def runtime_capabilities(store: BoardStore) -> list[dict[str, Any]]:
    home = Path.home()
    local_app_data = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
    codex_paths = list((local_app_data / "OpenAI" / "Codex" / "bin").glob("*/codex.exe"))
    antigravity_exe = local_app_data / "Programs" / "Antigravity" / "Antigravity.exe"
    project = store.paths.root
    antigravity_hook = project / ".agents" / "hooks.json"
    return [
        {
            "agent_id": "codex",
            "display_name": "Codex",
            "installed": bool(codex_paths),
            "integration": "MCP + lifecycle hooks + visible transcript outputs",
            "capture": "automatic for supported hook and transcript events",
            "enforcement": "hook-guarded; Codex documents incomplete interception for unified_exec and non-hook tools",
            "config_exists": (project / ".codex" / "config.toml").exists(),
        },
        {
            "agent_id": "claude_code",
            "display_name": "Claude Code",
            "installed": bool(shutil.which("claude") or shutil.which("claude.cmd")),
            "integration": "project MCP + lifecycle hooks + MessageDisplay/transcript outputs",
            "capture": "interactive TUI plaintext thinking summaries; print mode may return signed empty stubs",
            "enforcement": "PreToolUse approval gate for shell, edits, and write-shaped MCP calls",
            "config_exists": (project / ".claude" / "settings.json").exists(),
        },
        {
            "agent_id": "antigravity",
            "display_name": "Antigravity",
            "installed": antigravity_exe.exists(),
            "integration": "central MCP + workspace PreToolUse hook + read-only brain/artifact watcher",
            "capture": "synchronous pre-tool visible-thinking ingestion plus automatic watcher evidence",
            "enforcement": "live-verified workspace PreToolUse hard-deny gate; not an OS sandbox",
            "config_exists": (home / ".gemini" / "config" / "mcp_config.json").exists() and antigravity_hook.exists(),
        },
    ]


class BoardRequestHandler(BaseHTTPRequestHandler):
    server_version = "SharedReasoningBoard/1.0"

    @property
    def board_server(self) -> "BoardHttpServer":
        return self.server  # type: ignore[return-value]

    def log_message(self, format: str, *args: Any) -> None:
        if self.board_server.verbose:
            super().log_message(format, *args)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            self._api_get(parsed.path, parse_qs(parsed.query))
            return
        self._serve_static(parsed.path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if not parsed.path.startswith("/api/"):
            self._json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            return
        try:
            body = self._read_json()
            self._api_post(parsed.path, body)
        except (ValueError, KeyError) as exc:
            self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def _api_get(self, path: str, query: dict[str, list[str]]) -> None:
        store = self.board_server.store
        if path == "/api/overview":
            self._json(
                {
                    **store.overview(),
                    "project_root": str(store.paths.root),
                    "capabilities": runtime_capabilities(store),
                }
            )
        elif path == "/api/tasks":
            self._json(store.list_tasks())
        elif path == "/api/events":
            after = int(query.get("after", ["0"])[0])
            limit = min(1000, max(1, int(query.get("limit", ["300"])[0])))
            task_id = query.get("task", [""])[0]
            if after:
                events = store.list_events_since(after, limit)
                if task_id:
                    events = [event for event in events if event.get("task_id") == task_id]
            else:
                events = store.list_events(task_id=task_id or None, limit=limit)
            self._json(events)
        elif path == "/api/approvals":
            self._json(store.list_approvals(status=query.get("status", [None])[0]))
        elif path == "/api/bindings":
            self._json(store.list_runtime_bindings(active_only=query.get("all", ["0"])[0] != "1"))
        elif path == "/api/locks":
            self._json(store.list_locks(active_only=query.get("all", ["0"])[0] != "1"))
        elif path == "/api/artifacts":
            self._json(store.list_artifacts(task_id=query.get("task", [""])[0] or None, limit=500))
        elif path == "/api/capabilities":
            self._json(runtime_capabilities(store))
        elif path == "/api/supervision/policies":
            self._json(
                store.list_supervision_policies(
                    task_id=query.get("task", [""])[0] or None,
                    active_only=query.get("active", ["0"])[0] == "1",
                )
            )
        elif path == "/api/supervision/alerts":
            self._json(
                store.list_supervision_alerts(
                    task_id=query.get("task", [""])[0] or None,
                    status=query.get("status", [None])[0],
                )
            )
        elif path == "/api/reviews":
            self._json(
                store.list_review_dispatches(
                    task_id=query.get("task_id", [""])[0] or None,
                    alert_id=query.get("alert_id", [""])[0] or None,
                    status=query.get("status", [""])[0] or None,
                    limit=int(query.get("limit", ["100"])[0]),
                )
            )
        elif path == "/api/reviewer/status":
            self._json(
                {
                    "config": load_reviewer_config(store),
                    "pending_requests": len(store.list_pending_peer_review_requests(limit=100)),
                    "dispatches": store.list_review_dispatches(limit=20),
                }
            )
        elif path == "/api/antigravity/discover":
            self._json(self.board_server.watcher.discover_antigravity(limit=50))
        elif path == "/api/stream":
            self._stream_events(int(query.get("after", ["0"])[0]))
        else:
            self._json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    def _api_post(self, path: str, body: dict[str, Any]) -> None:
        store = self.board_server.store
        if path == "/api/tasks":
            title = str(body.get("title") or "").strip()
            if not title:
                raise ValueError("title is required")
            self._json(store.create_task(title, str(body.get("description") or "")), HTTPStatus.CREATED)
            return
        if path == "/api/bindings":
            self._json(
                store.bind_runtime(
                    agent_id=str(body.get("agent_id") or ""),
                    task_id=str(body.get("task_id") or ""),
                    workspace=str(body.get("workspace") or store.paths.root),
                    session_id=str(body.get("session_id") or ""),
                    metadata=body.get("metadata") if isinstance(body.get("metadata"), dict) else {},
                ),
                HTTPStatus.CREATED,
            )
            return
        if path == "/api/locks":
            self._json(
                store.acquire_lock(
                    task_id=str(body.get("task_id") or ""),
                    agent_id=str(body.get("agent_id") or ""),
                    resource=str(body.get("resource") or ""),
                    mode=str(body.get("mode") or "write"),
                    lease_seconds=int(body.get("lease_seconds") or 900),
                    reason=str(body.get("reason") or ""),
                ),
                HTTPStatus.CREATED,
            )
            return
        if path == "/api/watcher/scan":
            self._json(self.board_server.watcher.scan_once())
            return
        if path == "/api/supervision/policies":
            self._json(
                store.create_supervision_policy(
                    task_id=str(body.get("task_id") or ""),
                    name=str(body.get("name") or ""),
                    mode=str(body.get("mode") or "warn"),
                    target_agent=str(body.get("target_agent") or ""),
                    session_id=str(body.get("session_id") or ""),
                    allowed_resources=body.get("allowed_resources") if isinstance(body.get("allowed_resources"), list) else [],
                    denied_resources=body.get("denied_resources") if isinstance(body.get("denied_resources"), list) else [],
                    prohibited_patterns=body.get("prohibited_patterns") if isinstance(body.get("prohibited_patterns"), list) else [],
                    reviewer_agent=str(body.get("reviewer_agent") or ""),
                    created_by=str(body.get("created_by") or "human-ui"),
                ),
                HTTPStatus.CREATED,
            )
            return
        parts = [part for part in path.split("/") if part]
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "approvals" and parts[3] in {"approve", "reject"}:
            status = "approved" if parts[3] == "approve" else "rejected"
            self._json(
                store.decide_approval(
                    parts[2],
                    status,
                    str(body.get("reason") or ""),
                    str(body.get("decided_by") or "human-ui"),
                )
            )
            return
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "locks" and parts[3] == "release":
            self._json(store.release_lock(parts[2]))
            return
        if (
            len(parts) == 5
            and parts[:3] == ["api", "supervision", "alerts"]
            and parts[4] in {"acknowledge", "resolve", "dismiss"}
        ):
            statuses = {"acknowledge": "acknowledged", "resolve": "resolved", "dismiss": "dismissed"}
            self._json(
                store.resolve_supervision_alert(
                    parts[3],
                    status=statuses[parts[4]],
                    resolved_by=str(body.get("resolved_by") or "human-ui"),
                    resolution=str(body.get("resolution") or ""),
                )
            )
            return
        self._json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 2_000_000:
            raise ValueError("request body is too large")
        if not length:
            return {}
        value = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("request body must be a JSON object")
        return value

    def _json(self, value: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
        data = json.dumps(value, ensure_ascii=True, sort_keys=True).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _stream_events(self, after: int) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        cursor = after
        deadline = time.monotonic() + 25
        try:
            while time.monotonic() < deadline:
                events = self.board_server.store.list_events_since(cursor, 200)
                for event in events:
                    cursor = max(cursor, int(event.get("stream_rowid", cursor)))
                    data = json.dumps(event, ensure_ascii=True, separators=(",", ":"))
                    self.wfile.write(f"id: {cursor}\nevent: board-event\ndata: {data}\n\n".encode("utf-8"))
                if not events:
                    self.wfile.write(b": keepalive\n\n")
                self.wfile.flush()
                time.sleep(0.75)
        except (BrokenPipeError, ConnectionResetError):
            return

    def _serve_static(self, request_path: str) -> None:
        web_root = self.board_server.web_root
        relative = request_path.lstrip("/") or "index.html"
        target = (web_root / relative).resolve()
        if web_root not in target.parents and target != web_root:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        if not target.exists() or not target.is_file():
            target = web_root / "index.html"
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mimetypes.guess_type(target.name)[0] or "application/octet-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class BoardHttpServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        store: BoardStore,
        watcher: RuntimeWatcher,
        reviewer: ReviewerDispatcher,
        web_root: Path,
        *,
        verbose: bool = False,
    ):
        self.store = store
        self.watcher = watcher
        self.reviewer = reviewer
        self.web_root = web_root.resolve()
        self.verbose = verbose
        super().__init__(address, BoardRequestHandler)


def run_server(
    store: BoardStore,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    watch_interval: float = 2.0,
    verbose: bool = False,
) -> int:
    store.init()
    web_root = store.paths.root / "web"
    watcher = RuntimeWatcher(store)
    start_watcher_thread(watcher, watch_interval)
    reviewer = ReviewerDispatcher(store)
    start_reviewer_thread(reviewer)
    server = BoardHttpServer((host, port), store, watcher, reviewer, web_root, verbose=verbose)
    actual_port = int(server.server_address[1])
    state_path = store.paths.db_path.parent / "service.json"
    state_path.write_text(
        json.dumps(
            {
                "pid": os.getpid(),
                "host": host,
                "port": actual_port,
                "url": f"http://{host}:{actual_port}",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Shared Reasoning Board listening on http://{host}:{actual_port}", flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        watcher.stop()
        reviewer.stop()
        server.server_close()
        state_path.unlink(missing_ok=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Shared Reasoning Board live service")
    parser.add_argument("--db", default=str(default_db_path()))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--watch-interval", type=float, default=2.0)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    return run_server(
        BoardStore(Path(args.db)),
        host=args.host,
        port=args.port,
        watch_interval=args.watch_interval,
        verbose=args.verbose,
    )
