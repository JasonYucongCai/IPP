# chat_history/ — Persistence Layer

## Purpose

Manages all persistent state for Codex Local: projects, tasks, scheduled jobs, and AI memory. All data lives in this folder — nothing spills into the workspace root.

## Architecture

```
api.py          ← PUBLIC interface (import from here)
__init__.py     ← Package init
projects.py     ← ProjectManager: CRUD for projects and tasks
scheduler.py    ← TaskScheduler: background job runner (5 schedule types)
.codex/
  projects.json ← Project/task state (JSON)
  conversations/ ← One JSON record per web conversation
  ...memory     ← AI memory store
projects/       ← Project directories created here (e.g. projects/my-project/)
```

## Key Classes

| Class | Role |
|-------|------|
| `ProjectManager` | Singleton — creates/manages projects, their tasks, and global tasks. Persisted to `.codex/projects.json`. |
| `ConversationStore` | Saves, lists, loads and deletes web chat transcripts and engine message state under `.codex/conversations/`. Accessible through `chat_history.persistence` (v0.2.8 guarded and audited). |
| `TaskScheduler` | Background scheduler — supports interval, hourly, daily, weekly, and once schedule types. Each job runs the AI agent. |

## Public API

```python
from chat_history import ProjectManager, get_project_manager, TaskScheduler

# Project management
pm = get_project_manager()
proj = pm.create_project("My App", "A new web application")
tasks = pm.list_tasks(proj["id"])

# Task scheduling
scheduler = TaskScheduler()
scheduler.set_agent_factory(lambda: CodexEngine())
scheduler.add_task("daily-check", "check for errors", schedule_type="daily", time_str="09:00")
scheduler.start()
```

The web UI's History tab can resume a saved conversation under its original
engine, even after a server restart. Only user/assistant transcript entries are
sent to the browser; engine message state is used server-side for continuity.

## Schedule Types

| Type | Example | Description |
|------|---------|-------------|
| `interval` | Every 30 minutes | Run on fixed minute intervals |
| `hourly` | Every 3 hours | Run on fixed hour intervals |
| `daily` | At 09:00 | Run at specific time each day |
| `weekly` | Mon,Wed at 08:00 | Run on specific days |
| `once` | 2026-07-15 14:30 | Run once at specific datetime |

## Dependencies

- `config.py` — Workspace root for directory creation
- `agents/api.py` — ACP engine resolver (via factory callback, works with all 4 engines)
- `knowledge_graph/api.py` — KGP for persisting graph state
- `schedule` package — Cron-like scheduling library
