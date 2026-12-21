#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]
HOOK_LOG = PROJECT_ROOT / ".board" / "hook_invocations.jsonl"

BOARD_COMMAND_RE = re.compile(
    r"(^|\s)(python|py)(\.exe)?\s+(?:['\"]?[^'\"]*board\.py['\"]?|board\.py)(\s|$)",
    re.IGNORECASE,
)

SAFE_BOARD_SUBCOMMANDS = (
    " init",
    " task ",
    " event ",
    " events",
    " approvals ",
    " gate ",
    " intent ",
    " run ",
    " adapter ",
)

SHELL_TOOL_NAMES = {
    "bash",
    "shell",
    "local_shell",
    "exec_command",
    "unified_exec",
    "functions.exec_command",
}


def read_input(path: str | None) -> str:
    if path:
        return Path(path).read_text(encoding="utf-8-sig")
    if sys.stdin.isatty():
        return ""
    return sys.stdin.read()


def find_command(value: Any) -> str | None:
    if isinstance(value, dict):
        for key in ("command", "cmd", "shell_command"):
            item = value.get(key)
            if isinstance(item, str) and item.strip():
                return item.strip()
        for key in ("tool_input", "input", "params", "arguments", "payload"):
            found = find_command(value.get(key))
            if found:
                return found
        for item in value.values():
            found = find_command(item)
            if found:
                return found
    elif isinstance(value, list):
        for item in value:
            found = find_command(item)
            if found:
                return found
    return None


def payload_tool_name(payload: Any) -> str | None:
    if isinstance(payload, dict):
        tool_name = payload.get("tool_name")
        if isinstance(tool_name, str) and tool_name.strip():
            return tool_name.strip()
    return None


def is_shell_tool(tool_name: str | None, command: str | None) -> bool:
    if not tool_name:
        # Local smoke tests often pass only a command-shaped payload.
        return command is not None
    normalized = tool_name.strip().lower()
    return normalized in SHELL_TOOL_NAMES or normalized.endswith(".exec_command")


def is_board_command(command: str) -> bool:
    normalized = f" {command.strip()} "
    if not BOARD_COMMAND_RE.search(normalized):
        return False
    lower = normalized.lower()
    return any(part in lower for part in SAFE_BOARD_SUBCOMMANDS)


def diagnostic_payload(
    allowed: bool,
    decision: str,
    reason: str,
    command: str | None,
    input_seen: bool,
    tool_name: str | None,
    hook_event_name: str | None,
) -> dict[str, Any]:
    return {
        "allowed": allowed,
        "command": command,
        "decision": decision,
        "hook_event_name": hook_event_name,
        "input_seen": input_seen,
        "policy": "shared-reasoning-board-pretooluse-v2",
        "reason": reason,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "tool_name": tool_name,
    }


def write_log(diagnostic: dict[str, Any]) -> None:
    try:
        HOOK_LOG.parent.mkdir(parents=True, exist_ok=True)
        with HOOK_LOG.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(diagnostic, sort_keys=True) + "\n")
    except Exception:
        # Hooks should not fail closed because diagnostic logging failed.
        pass


def emit_allow(diagnostic: dict[str, Any]) -> int:
    write_log(diagnostic)
    print(json.dumps({"sharedReasoningBoard": diagnostic}, sort_keys=True))
    return 0


def emit_deny(diagnostic: dict[str, Any]) -> int:
    write_log(diagnostic)
    reason = str(diagnostic["reason"])
    print(
        json.dumps(
            {
                "decision": "block",
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                },
                "reason": reason,
                "sharedReasoningBoard": diagnostic,
            },
            sort_keys=True,
        )
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Codex PreToolUse board guard for shell commands")
    parser.add_argument("--input-file", help="Read hook payload from a file for local smoke tests")
    args = parser.parse_args(argv)

    raw = read_input(args.input_file)
    input_seen = bool(raw.strip())
    if not input_seen:
        diagnostic = diagnostic_payload(
            True,
            "allow_unknown_payload",
            "No hook payload was available to inspect.",
            None,
            False,
            None,
            None,
        )
        return emit_allow(diagnostic)

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        diagnostic = diagnostic_payload(
            True,
            "allow_unparseable_payload",
            f"Hook payload was not JSON: {exc}",
            None,
            True,
            None,
            None,
        )
        return emit_allow(diagnostic)

    command = find_command(payload)
    tool_name = payload_tool_name(payload)
    hook_event_name = payload.get("hook_event_name") if isinstance(payload, dict) else None
    if not isinstance(hook_event_name, str):
        hook_event_name = None

    if not is_shell_tool(tool_name, command):
        diagnostic = diagnostic_payload(
            True,
            "allow_non_shell_tool",
            "Hook invocation was not for a shell tool.",
            command,
            True,
            tool_name,
            hook_event_name,
        )
        return emit_allow(diagnostic)

    if not command:
        diagnostic = diagnostic_payload(
            True,
            "allow_no_command_field",
            "No shell command field was found in the hook payload.",
            None,
            True,
            tool_name,
            hook_event_name,
        )
        return emit_allow(diagnostic)

    if is_board_command(command):
        diagnostic = diagnostic_payload(
            True,
            "allow_board_command",
            "Board CLI command is allowed.",
            command,
            True,
            tool_name,
            hook_event_name,
        )
        return emit_allow(diagnostic)

    reason = (
        "Direct shell command blocked by Shared Reasoning Board policy. "
        "Publish intent first, wait for approval, then run through: python board.py run --task TASK_ID -- <command>"
    )
    diagnostic = diagnostic_payload(
        False,
        "block_direct_shell",
        reason,
        command,
        True,
        tool_name,
        hook_event_name,
    )
    return emit_deny(diagnostic)


if __name__ == "__main__":
    raise SystemExit(main())


