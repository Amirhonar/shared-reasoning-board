from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from .storage import BoardStore


def _safe_text(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _artifact_text(store: BoardStore, path: str) -> str:
    root = store.paths.root.resolve()
    artifact_path = (root / path).resolve()
    if root not in artifact_path.parents and artifact_path != root:
        return ""
    if not artifact_path.exists():
        return ""
    return artifact_path.read_text(encoding="utf-8-sig")


def collect_snapshot(store: BoardStore, *, limit: int = 25, include_artifact_text: bool = False) -> dict[str, Any]:
    tasks = store.list_tasks()[:limit]
    approvals = store.list_approvals()
    events = store.list_events(limit=limit * 20)
    artifacts = store.list_artifacts(limit=limit * 10)
    if include_artifact_text:
        artifacts = [
            {
                **artifact,
                "text": _artifact_text(store, artifact["path"]),
            }
            for artifact in artifacts
        ]
    return {
        "project_root": str(store.paths.root),
        "board_db": str(store.paths.db_path),
        "tasks": tasks,
        "approvals": approvals,
        "events": events,
        "artifacts": artifacts,
    }


def render_snapshot_html(snapshot: dict[str, Any]) -> str:
    tasks = snapshot["tasks"]
    approvals = snapshot["approvals"]
    events = snapshot["events"]
    artifacts = snapshot["artifacts"]
    pending = [approval for approval in approvals if approval["status"] == "pending"]
    approved = [approval for approval in approvals if approval["status"] == "approved"]
    rejected = [approval for approval in approvals if approval["status"] == "rejected"]
    evaluations = [event for event in events if event["event_type"] == "result_evaluation"]
    gaps = [event for event in events if event["event_type"] == "adapter_enforcement_gap"]
    policy_blocks = [event for event in events if event["event_type"] == "policy_blocked_intent"]
    data_json = json.dumps(snapshot, indent=2, sort_keys=True)

    def stat(label: str, value: int) -> str:
        return f'<div class="stat"><span>{_safe_text(label)}</span><strong>{value}</strong></div>'

    task_rows = "\n".join(
        f"<tr><td>{_safe_text(task['id'])}</td><td>{_safe_text(task['title'])}</td>"
        f"<td>{_safe_text(task['status'])}</td><td>{_safe_text(task['created_at'])}</td></tr>"
        for task in tasks
    )
    approval_rows = "\n".join(
        f"<tr><td>{_safe_text(approval['id'])}</td><td>{_safe_text(approval['status'])}</td>"
        f"<td>{_safe_text(approval['task_id'])}</td><td>{_safe_text(approval['reason'])}</td>"
        f"<td>{_safe_text(approval['decided_by'])}</td></tr>"
        for approval in approvals[:50]
    )
    event_items = "\n".join(
        f"<li><code>{_safe_text(event['event_type'])}</code> "
        f"<span>{_safe_text(event['timestamp'])}</span> "
        f"<strong>{_safe_text(event['summary'])}</strong>"
        f"<small>{_safe_text(event['id'])}</small></li>"
        for event in events[:100]
    )
    artifact_rows = "\n".join(
        f"<tr><td>{_safe_text(artifact['path'])}</td><td>{_safe_text(artifact['summary'])}</td>"
        f"<td>{_safe_text(artifact['created_at'])}</td></tr>"
        for artifact in artifacts[:50]
    )

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Shared Reasoning Board</title>
  <style>
    :root {{
      color-scheme: light;
      --ink: #172026;
      --muted: #5f6f7a;
      --line: #d8dee3;
      --panel: #ffffff;
      --band: #f4f7f8;
      --accent: #126b68;
      --warn: #9a5b12;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font: 14px/1.45 "Segoe UI", Arial, sans-serif;
      color: var(--ink);
      background: var(--band);
    }}
    header {{
      padding: 24px 32px 14px;
      border-bottom: 1px solid var(--line);
      background: #fff;
    }}
    h1 {{ margin: 0 0 6px; font-size: 24px; }}
    h2 {{ margin: 0 0 12px; font-size: 16px; }}
    main {{ padding: 20px 32px 36px; display: grid; gap: 18px; }}
    section {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 16px;
    }}
    .stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 10px; }}
    .stat {{ border: 1px solid var(--line); border-radius: 6px; padding: 10px 12px; background: #fbfcfd; }}
    .stat span {{ display: block; color: var(--muted); font-size: 12px; }}
    .stat strong {{ font-size: 22px; color: var(--accent); }}
    table {{ width: 100%; border-collapse: collapse; }}
    th, td {{ text-align: left; border-bottom: 1px solid var(--line); padding: 8px; vertical-align: top; }}
    th {{ color: var(--muted); font-weight: 600; font-size: 12px; }}
    code {{ color: var(--accent); }}
    small {{ display: block; color: var(--muted); }}
    ul {{ list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }}
    li {{ border-bottom: 1px solid var(--line); padding-bottom: 8px; }}
    details {{ border: 1px solid var(--line); border-radius: 6px; padding: 10px 12px; background: #fbfcfd; }}
    summary {{ cursor: pointer; font-weight: 600; }}
    pre {{ white-space: pre-wrap; overflow-wrap: anywhere; max-height: 520px; overflow: auto; }}
  </style>
</head>
<body>
  <header>
    <h1>Shared Reasoning Board</h1>
    <div>{_safe_text(snapshot['project_root'])}</div>
  </header>
  <main>
    <section>
      <h2>Overview</h2>
      <div class="stats">
        {stat("Tasks", len(tasks))}
        {stat("Pending", len(pending))}
        {stat("Approved", len(approved))}
        {stat("Rejected", len(rejected))}
        {stat("Evaluations", len(evaluations))}
        {stat("Policy Blocks", len(policy_blocks))}
        {stat("Gaps", len(gaps))}
        {stat("Artifacts", len(artifacts))}
      </div>
    </section>
    <section>
      <h2>Tasks</h2>
      <table><thead><tr><th>ID</th><th>Title</th><th>Status</th><th>Created</th></tr></thead><tbody>{task_rows}</tbody></table>
    </section>
    <section>
      <h2>Approvals</h2>
      <table><thead><tr><th>ID</th><th>Status</th><th>Task</th><th>Reason</th><th>Decided By</th></tr></thead><tbody>{approval_rows}</tbody></table>
    </section>
    <section>
      <h2>Recent Events</h2>
      <ul>{event_items}</ul>
    </section>
    <section>
      <h2>Artifacts</h2>
      <table><thead><tr><th>Path</th><th>Summary</th><th>Created</th></tr></thead><tbody>{artifact_rows}</tbody></table>
    </section>
    <section>
      <h2>Raw Snapshot</h2>
      <details><summary>Show JSON</summary><pre>{_safe_text(data_json)}</pre></details>
    </section>
  </main>
</body>
</html>
"""


def export_ui_snapshot(
    store: BoardStore,
    *,
    output_path: Path,
    limit: int = 25,
    include_artifact_text: bool = False,
) -> dict[str, Any]:
    snapshot = collect_snapshot(store, limit=limit, include_artifact_text=include_artifact_text)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_snapshot_html(snapshot), encoding="utf-8")
    return {
        "path": str(output_path),
        "task_count": len(snapshot["tasks"]),
        "approval_count": len(snapshot["approvals"]),
        "event_count": len(snapshot["events"]),
        "artifact_count": len(snapshot["artifacts"]),
    }
