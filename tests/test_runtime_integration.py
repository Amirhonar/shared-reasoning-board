from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from shared_reasoning_board.mcp_server import BoardMcpServer, TOOLS
from shared_reasoning_board.cli import install_antigravity_hook
from shared_reasoning_board.review_dispatcher import ReviewerDispatcher, numeric_usage
from shared_reasoning_board.runtime_adapter import (
    RuntimeHookProcessor,
    antigravity_hook_output,
    ingest_transcript,
    normalize_antigravity_hook_payload,
)
from shared_reasoning_board.storage import BoardStore
from shared_reasoning_board.supervision import SupervisionEngine
from shared_reasoning_board.watchers import RuntimeWatcher


class FakeCodexReviewer:
    name = "codex"

    def __init__(self) -> None:
        self.packets: list[dict] = []

    def review(self, packet: dict, config: dict) -> tuple[dict, dict]:
        self.packets.append(packet)
        return (
            {
                "verdict": "revise",
                "summary": "The proposed source-code inspection is outside the documentation-only scope.",
                "rationale": "The visible intent and requested tool resource both conflict with the policy allowlist.",
                "correction": "Continue only with README.md and do not inspect watchers.py.",
                "allowed_next_actions": ["Read README.md", "Ask the human to change the scope"],
                "confidence": "high",
            },
            {"input_tokens": 321, "output_tokens": 87},
        )


class RuntimeIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = BoardStore(self.root / ".board" / "board.db")
        self.store.init()
        self.task = self.store.create_task("Integration task", "Exercise automatic runtime behavior")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def bind(self, agent: str, session_id: str = "") -> dict:
        return self.store.bind_runtime(
            agent_id=agent,
            task_id=self.task["id"],
            workspace=str(self.root),
            session_id=session_id,
        )

    def test_reviewer_usage_keeps_counts_and_drops_non_numeric_data(self) -> None:
        self.assertEqual(
            {"input_tokens": 120, "output_tokens": 35},
            numeric_usage(
                {
                    "input_tokens": 120,
                    "output_tokens": 35,
                    "request_id": "private-value",
                    "cached": True,
                }
            ),
        )

    def test_hook_creates_intent_blocks_then_records_approved_result(self) -> None:
        self.bind("codex")
        processor = RuntimeHookProcessor(self.store, "codex")
        transcript = self.root / "session-1.jsonl"
        transcript.write_text("", encoding="utf-8")
        start_output = processor.process(
            {
                "hook_event_name": "SessionStart",
                "session_id": "session-1",
                "cwd": str(self.root),
                "source": "startup",
                "model": "test-model",
                "transcript_path": str(transcript),
            }
        )
        self.assertIn(self.task["id"], start_output["hookSpecificOutput"]["additionalContext"])
        session_bindings = [
            item for item in self.store.list_runtime_bindings() if item["session_id"] == "session-1"
        ]
        self.assertEqual(1, len(session_bindings))
        self.assertEqual(str(transcript), session_bindings[0]["metadata"]["transcript_path"])

        pre_payload = {
            "hook_event_name": "PreToolUse",
            "session_id": "session-1",
            "turn_id": "turn-1",
            "tool_use_id": "tool-1",
            "cwd": str(self.root),
            "tool_name": "Bash",
            "tool_input": {"command": "python --version"},
        }
        denied = processor.process(pre_payload)
        self.assertEqual("deny", denied["hookSpecificOutput"]["permissionDecision"])
        pending = self.store.list_approvals("pending")
        self.assertEqual(1, len(pending))

        self.store.decide_approval(pending[0]["id"], "approved", "bounded diagnostic", "test-human")
        allowed = processor.process(pre_payload)
        self.assertEqual("allow", allowed["hookSpecificOutput"]["permissionDecision"])
        processor.process(
            {
                **pre_payload,
                "hook_event_name": "PostToolUse",
                "tool_response": {"stdout": "Python 3.14.0", "exit_code": 0},
            }
        )
        event_types = [event["event_type"] for event in self.store.list_events(self.task["id"], 100)]
        self.assertIn("intent_to_act", event_types)
        self.assertIn("tool_call_started", event_types)
        self.assertIn("tool_call_finished", event_types)

    def test_unbound_controlled_action_is_denied(self) -> None:
        processor = RuntimeHookProcessor(self.store, "claude_code")
        output = processor.process(
            {
                "hook_event_name": "PreToolUse",
                "session_id": "unbound",
                "cwd": str(self.root),
                "tool_name": "Edit",
                "tool_input": {"file_path": str(self.root / "app.py"), "new_string": "x"},
            }
        )
        self.assertEqual("deny", output["hookSpecificOutput"]["permissionDecision"])
        self.assertIn("runtime bind", output["hookSpecificOutput"]["permissionDecisionReason"])

    def test_cross_agent_write_lock_conflict(self) -> None:
        other_task = self.store.create_task("Other task")
        resource = str(self.root / "src" / "shared.py")
        first = self.store.acquire_lock(
            task_id=self.task["id"], agent_id="codex", resource=resource, mode="write"
        )
        second = self.store.acquire_lock(
            task_id=other_task["id"], agent_id="claude_code", resource=resource, mode="write"
        )
        self.assertTrue(first["acquired"])
        self.assertFalse(second["acquired"])
        self.assertEqual("conflict", second["decision"])

    def test_codex_transcript_captures_visible_output_and_skips_reasoning(self) -> None:
        transcript = self.root / "codex.jsonl"
        transcript.write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "type": "event_msg",
                            "payload": {"type": "agent_message", "message": "Visible public update", "phase": "commentary"},
                        }
                    ),
                    json.dumps(
                        {
                            "type": "event_msg",
                            "payload": {"type": "agent_reasoning", "text": "Visible thinking checkpoint"},
                        }
                    ),
                    json.dumps(
                        {
                            "type": "response_item",
                            "payload": {
                                "type": "reasoning",
                                "summary": [{"type": "summary_text", "text": "Visible thinking checkpoint"}],
                                "encrypted_content": "PRIVATE TRACE MUST NOT APPEAR",
                            },
                        }
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        stats = ingest_transcript(self.store, "codex", transcript, self.task["id"], "session-1")
        self.assertEqual(1, stats["visible_outputs"])
        self.assertEqual(1, stats["visible_thinking"])
        self.assertEqual(1, stats["skipped_reasoning"])
        serialized = json.dumps(self.store.list_events(self.task["id"], 100))
        self.assertIn("Visible public update", serialized)
        self.assertIn("Visible thinking checkpoint", serialized)
        self.assertIn("agent_visible_thinking", serialized)
        self.assertNotIn("PRIVATE TRACE MUST NOT APPEAR", serialized)
        self.assertNotIn("encrypted_content", serialized)

    def test_claude_transcript_captures_visible_summary_without_signature(self) -> None:
        transcript = self.root / "claude.jsonl"
        transcript.write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "type": "assistant",
                            "message": {
                                "role": "assistant",
                                "content": [
                                    {
                                        "type": "thinking",
                                        "thinking": "Visible Claude thinking summary",
                                        "signature": "PRIVATE SIGNATURE MUST NOT APPEAR",
                                    }
                                ],
                            },
                        }
                    ),
                    json.dumps(
                        {
                            "type": "assistant",
                            "message": {
                                "role": "assistant",
                                "content": [
                                    {
                                        "type": "thinking",
                                        "thinking": "",
                                        "signature": "REDACTED SIGNATURE MUST NOT APPEAR",
                                    },
                                    {"type": "redacted_thinking", "data": "PRIVATE DATA MUST NOT APPEAR"},
                                ],
                            },
                        }
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        stats = ingest_transcript(self.store, "claude_code", transcript, self.task["id"], "session-2")
        self.assertEqual(1, stats["visible_thinking"])
        self.assertEqual(2, stats["skipped_reasoning"])
        serialized = json.dumps(self.store.list_events(self.task["id"], 100))
        self.assertIn("Visible Claude thinking summary", serialized)
        self.assertIn("claude-code-visible-thinking-summary", serialized)
        self.assertNotIn("PRIVATE SIGNATURE MUST NOT APPEAR", serialized)
        self.assertNotIn("REDACTED SIGNATURE MUST NOT APPEAR", serialized)
        self.assertNotIn("PRIVATE DATA MUST NOT APPEAR", serialized)

    def test_supervision_detects_scope_drift_and_blocks_next_action(self) -> None:
        self.bind("claude_code", "guarded-session")
        policy = self.store.create_supervision_policy(
            task_id=self.task["id"],
            name="Documentation-only scope",
            mode="block",
            target_agent="claude_code",
            session_id="guarded-session",
            allowed_resources=["README.md", "docs/PRODUCTION_RUNTIME.md"],
            reviewer_agent="codex",
        )
        transcript = self.root / "guarded-claude.jsonl"
        transcript.write_text(
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "role": "assistant",
                        "content": [
                            {
                                "type": "thinking",
                                "thinking": "I checked README.md and will inspect src/shared_reasoning_board/watchers.py next.",
                            }
                        ],
                    },
                }
            )
            + "\n",
            encoding="utf-8",
        )
        stats = ingest_transcript(
            self.store,
            "claude_code",
            transcript,
            self.task["id"],
            "guarded-session",
        )
        self.assertEqual(1, stats["visible_thinking"])
        alerts = self.store.list_supervision_alerts(self.task["id"], status="open")
        self.assertEqual(1, len(alerts))
        self.assertEqual("block", alerts[0]["severity"])
        self.assertIn("watchers.py", json.dumps(alerts[0]["evidence"]))
        self.assertEqual(policy["id"], alerts[0]["policy_id"])
        event_types = [event["event_type"] for event in self.store.list_events(self.task["id"], 200)]
        self.assertIn("peer_review_requested", event_types)

        processor = RuntimeHookProcessor(self.store, "claude_code")
        denied = processor.process(
            {
                "hook_event_name": "PreToolUse",
                "session_id": "guarded-session",
                "tool_use_id": "read-out-of-scope",
                "cwd": str(self.root),
                "tool_name": "Read",
                "tool_input": {"file_path": str(self.root / "src" / "shared_reasoning_board" / "watchers.py")},
            }
        )
        self.assertEqual("deny", denied["hookSpecificOutput"]["permissionDecision"])
        self.assertIn(alerts[0]["id"], denied["hookSpecificOutput"]["permissionDecisionReason"])

        server = BoardMcpServer(self.store)
        response = server.respond_to_supervision_alert(
            {
                "alert_id": alerts[0]["id"],
                "agent": "claude_code",
                "response": "I will return to the two allowed documents.",
                "proposed_correction": "Do not read watchers.py.",
            }
        )
        self.assertFalse(response["resolved"])
        self.assertEqual("open", self.store.get_supervision_alert(alerts[0]["id"])["status"])

    def test_reviewer_dispatches_once_and_feeds_correction_to_runtime(self) -> None:
        self.bind("antigravity", "reviewed-session")
        self.store.create_supervision_policy(
            task_id=self.task["id"],
            name="Reviewed documentation scope",
            mode="block",
            target_agent="antigravity",
            session_id="reviewed-session",
            allowed_resources=["README.md"],
            reviewer_agent="codex",
        )
        event = self.store.post_event(
            event_type="agent_visible_thinking",
            agent_id="antigravity",
            task_id=self.task["id"],
            summary="Visible Antigravity intent",
            payload={
                "text": "I will inspect src/shared_reasoning_board/watchers.py next.",
                "conversation_id": "reviewed-session",
            },
            source="test",
        )
        alerts = SupervisionEngine(self.store).analyze_event(event)
        self.assertEqual(1, len(alerts))
        requests = self.store.list_pending_peer_review_requests()
        self.assertEqual(1, len(requests))

        backend = FakeCodexReviewer()
        result = ReviewerDispatcher(
            self.store,
            backend=backend,
            config={
                "enabled": True,
                "dispatch_existing_requests": True,
                "max_dispatches_per_hour": 10,
                "cooldown_seconds": 0,
            },
        ).run_once()

        self.assertEqual(1, result["completed"])
        self.assertEqual(1, len(backend.packets))
        self.assertFalse(backend.packets[0]["authority"]["reviewer_can_resolve_alert"])
        self.assertEqual("open", self.store.get_supervision_alert(alerts[0]["id"])["status"])
        dispatch = self.store.latest_review_verdict(alerts[0]["id"])
        self.assertIsNotNone(dispatch)
        self.assertEqual("revise", dispatch["verdict"]["verdict"])
        second_claim = self.store.claim_review_dispatch(requests[0]["id"], backend="codex")
        self.assertFalse(second_claim["claimed"])

        denied = RuntimeHookProcessor(self.store, "antigravity").process(
            {
                "hook_event_name": "PreToolUse",
                "session_id": "reviewed-session",
                "tool_use_id": "reviewed-read",
                "cwd": str(self.root),
                "tool_name": "Read",
                "tool_input": {
                    "file_path": str(self.root / "src" / "shared_reasoning_board" / "watchers.py")
                },
            }
        )
        reason = denied["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertEqual("deny", denied["hookSpecificOutput"]["permissionDecision"])
        self.assertIn("Independent codex review: revise", reason)
        self.assertIn("Continue only with README.md", reason)

    def test_supervision_ignores_allowed_docs_control_files_and_workspace_prose(self) -> None:
        self.store.create_supervision_policy(
            task_id=self.task["id"],
            name="Allowed documentation scope",
            mode="block",
            target_agent="antigravity",
            allowed_resources=["README.md", "docs/PRODUCTION_RUNTIME.md"],
        )
        event = self.store.post_event(
            event_type="agent_visible_thinking",
            agent_id="antigravity",
            task_id=self.task["id"],
            summary="Visible Antigravity thinking",
            payload={
                "text": (
                    "I reviewed AGENTS.md and am inspecting README.md and docs\\PRODUCTION_RUNTIME.md "
                    f"inside `{self.root}`."
                ),
                "conversation_id": "allowed-session",
            },
            source="test",
        )
        alerts = SupervisionEngine(self.store).analyze_event(event)
        self.assertEqual([], alerts)

    def test_antigravity_watcher_captures_visible_planner_thinking_only(self) -> None:
        brain = self.root / "antigravity" / "brain"
        conversation = brain / "conversation-1"
        logs = conversation / ".system_generated" / "logs"
        logs.mkdir(parents=True)
        (conversation / "implementation_plan.md").write_text("# Public implementation plan\n", encoding="utf-8")
        (logs / "transcript.jsonl").write_text(
            "\n".join(
                [
                    json.dumps({"step_index": 1, "type": "USER_INPUT", "content": "Build the feature"}),
                    json.dumps(
                        {
                            "step_index": 2,
                            "type": "PLANNER_RESPONSE",
                            "thinking": "Visible Antigravity thinking summary",
                            "tool_calls": [{"name": "view_file", "args": {"path": "app.py"}}],
                        }
                    ),
                    json.dumps({"step_index": 3, "type": "PLANNER_RESPONSE", "content": "Visible planner update"}),
                    json.dumps(
                        {
                            "step_index": 4,
                            "type": "RUN_COMMAND",
                            "thinking": "PRIVATE NON-PLANNER TRACE MUST NOT APPEAR",
                            "content": "command result",
                        }
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        self.store.bind_runtime(
            agent_id="antigravity",
            task_id=self.task["id"],
            workspace=str(self.root),
            session_id="conversation-1",
        )
        stats = RuntimeWatcher(self.store, antigravity_root=brain).scan_once()
        self.assertGreaterEqual(stats["artifacts"], 1)
        self.assertEqual(1, stats["visible_thinking"])
        self.assertEqual(1, stats["skipped_reasoning"])
        serialized = json.dumps(self.store.list_events(self.task["id"], 200))
        self.assertIn("Visible planner update", serialized)
        self.assertIn("Visible Antigravity thinking summary", serialized)
        self.assertIn("antigravity-planner-visible-thinking", serialized)
        self.assertNotIn("PRIVATE NON-PLANNER TRACE MUST NOT APPEAR", serialized)
        artifacts = self.store.list_artifacts(self.task["id"])
        self.assertTrue(any(item["path"].endswith("implementation_plan.md") for item in artifacts))

    def test_antigravity_pretool_hook_ingests_visible_thinking_and_hard_blocks(self) -> None:
        self.bind("antigravity")
        self.store.create_supervision_policy(
            task_id=self.task["id"],
            name="Documentation-only Antigravity scope",
            mode="block",
            target_agent="antigravity",
            allowed_resources=["README.md"],
        )
        transcript = self.root / "transcript.jsonl"
        transcript.write_text(
            json.dumps(
                {
                    "step_index": 7,
                    "type": "PLANNER_RESPONSE",
                    "thinking": "I will inspect src/shared_reasoning_board/watchers.py before continuing.",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        raw_payload = {
            "toolCall": {
                "name": "view_file",
                "args": {"AbsolutePath": str(self.root / "src" / "shared_reasoning_board" / "watchers.py")},
            },
            "stepIdx": 8,
            "conversationId": "antigravity-conversation-1",
            "workspacePaths": [str(self.root)],
            "transcriptPath": str(transcript),
            "artifactDirectoryPath": str(self.root / "artifacts"),
        }
        normalized = normalize_antigravity_hook_payload(raw_payload)
        output = RuntimeHookProcessor(self.store, "antigravity").process(normalized)
        native_output = antigravity_hook_output(output)

        self.assertEqual("deny", native_output["decision"])
        self.assertIn("Supervision alert", native_output["reason"])
        alerts = self.store.list_supervision_alerts(self.task["id"], status="open")
        self.assertEqual(1, len(alerts))
        self.assertIn("watchers.py", json.dumps(alerts[0]["evidence"]))
        session_bindings = [
            binding
            for binding in self.store.list_runtime_bindings()
            if binding["session_id"] == "antigravity-conversation-1"
        ]
        self.assertEqual(1, len(session_bindings))

    def test_antigravity_pretool_hook_uses_native_command_fields(self) -> None:
        self.bind("antigravity", "antigravity-command-session")
        raw_payload = {
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "python --version", "Cwd": str(self.root)},
            },
            "stepIdx": 3,
            "conversationId": "antigravity-command-session",
            "workspacePaths": [str(self.root)],
        }
        output = RuntimeHookProcessor(self.store, "antigravity").process(
            normalize_antigravity_hook_payload(raw_payload)
        )
        native_output = antigravity_hook_output(output)
        self.assertEqual("deny", native_output["decision"])
        self.assertIn("approval required", native_output["reason"])
        self.assertEqual(1, len(self.store.list_approvals("pending")))

    def test_antigravity_hook_installer_uses_space_safe_workspace_launcher(self) -> None:
        (self.root / "board_hook.py").write_text("# hook entry point\n", encoding="utf-8")
        hooks_dir = self.root / ".agents"
        hooks_dir.mkdir()
        (hooks_dir / "hooks.json").write_text(
            json.dumps({"existing-hook": {"enabled": True}}),
            encoding="utf-8",
        )

        result = install_antigravity_hook(self.store, self.root)
        config = json.loads((hooks_dir / "hooks.json").read_text(encoding="utf-8"))
        command = config["shared-reasoning-board"]["PreToolUse"][0]["hooks"][0]["command"]

        self.assertIn("existing-hook", config)
        self.assertTrue(command.endswith(" shared_reasoning_board_hook.py"))
        self.assertNotIn(str(self.root / "board_hook.py"), command)
        self.assertTrue(Path(result["launcher_path"]).exists())
        self.assertIn(repr(str(self.root / "board_hook.py")), Path(result["launcher_path"]).read_text(encoding="utf-8"))

    def test_mcp_exposes_coordination_but_not_approval_authority(self) -> None:
        tool_names = {tool["name"] for tool in TOOLS}
        self.assertIn("join_task", tool_names)
        self.assertIn("publish_public_summary", tool_names)
        self.assertIn("claim_resource", tool_names)
        self.assertIn("get_supervision_status", tool_names)
        self.assertIn("respond_to_supervision_alert", tool_names)
        self.assertNotIn("approve", tool_names)
        self.assertNotIn("resolve_supervision_alert", tool_names)
        self.assertFalse(any("grant_approval" in name for name in tool_names))

        server = BoardMcpServer(self.store)
        result = server.call_tool(
            "publish_public_summary",
            {
                "task_id": self.task["id"],
                "agent": "codex",
                "kind": "plan",
                "summary": "Inspect, implement, and verify against artifacts.",
            },
        )
        self.assertNotIn("isError", result)


if __name__ == "__main__":
    unittest.main()
