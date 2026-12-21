#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from shared_reasoning_board.runtime_adapter import (
    RuntimeHookProcessor,
    antigravity_hook_output,
    normalize_antigravity_hook_payload,
)
from shared_reasoning_board.storage import BoardStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Shared Reasoning runtime lifecycle hook")
    parser.add_argument("--runtime", choices=["codex", "claude_code", "antigravity"], required=True)
    parser.add_argument("--db", default=str(ROOT / ".board" / "board.db"))
    args = parser.parse_args(argv)
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise ValueError("hook input must be a JSON object")
        store = BoardStore(Path(args.db))
        store.init()
        if args.runtime == "antigravity":
            normalized = normalize_antigravity_hook_payload(payload)
            output = antigravity_hook_output(RuntimeHookProcessor(store, args.runtime).process(normalized))
        else:
            output = RuntimeHookProcessor(store, args.runtime).process(payload)
        if output is not None:
            print(json.dumps(output, ensure_ascii=True, separators=(",", ":")))
        return 0
    except Exception as exc:
        # A broken observability hook must be visible, but should not silently corrupt product behavior.
        if args.runtime == "antigravity":
            print(json.dumps({"decision": "force_ask", "reason": f"Shared Reasoning hook error: {exc}"}))
        else:
            print(json.dumps({"sharedReasoningBoardHookError": str(exc)}))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
