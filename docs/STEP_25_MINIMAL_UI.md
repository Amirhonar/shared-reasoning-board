# Step 25: Minimal Local UI

## Objective

Add a minimal local UI for inspecting the board without introducing a web framework.

## Added Files

```text
src/shared_reasoning_board/ui_snapshot.py
ui/board_snapshot.html
```

## Added Command

```powershell
python board.py ui export --output ui/board_snapshot.html --limit 30
```

The generated HTML shows:

```text
overview stats
tasks
approvals
recent events
artifacts
raw JSON snapshot
```

## Verification

Export result:

```text
path: C:\path\to\shared-reasoning-board\ui\board_snapshot.html
task_count: 9
approval_count: 8
event_count: 37
artifact_count: 7
```

This is a static snapshot, not a live server. Regenerate it after new board activity.

