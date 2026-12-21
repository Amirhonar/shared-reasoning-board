#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from shared_reasoning_board.storage import BoardStore
from shared_reasoning_board.watchers import RuntimeWatcher


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Shared Reasoning runtime evidence watcher")
    parser.add_argument("--db", default=str(ROOT / ".board" / "board.db"))
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--discover-antigravity", action="store_true")
    parser.add_argument("--interval", type=float, default=2.0)
    args = parser.parse_args(argv)
    store = BoardStore(Path(args.db))
    store.init()
    watcher = RuntimeWatcher(store)
    if args.discover_antigravity:
        print(json.dumps(watcher.discover_antigravity(limit=50), indent=2))
        return 0
    if args.once:
        print(json.dumps(watcher.scan_once(), indent=2))
        return 0
    try:
        watcher.run(args.interval)
    except KeyboardInterrupt:
        watcher.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
