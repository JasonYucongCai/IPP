# ui/ — Web Interface

## Purpose

Flask-based web server that provides a REST API and a single-page application (SPA) for interacting with the Codex agent. The frontend is vanilla JavaScript with no framework dependencies.

## Architecture

```
api.py          ← PUBLIC interface (import from here)
__init__.py     ← Package init
web_server.py   ← Flask app with all REST API routes + SPA serving
templates/
  index.html    ← Single-page application (chat, files, schedule, tasks panels)
```

## REST API Endpoints

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/` | Serve SPA |
| `POST` | `/api/chat` | Send message → AI response |
| `POST` | `/api/reset` | Clear conversation |
| `GET` | `/api/files` | List workspace directory |
| `POST` | `/api/file/read` | Read file contents |
| `POST` | `/api/file/write` | Write/save file |
| `POST` | `/api/shell` | Run shell command |
| `POST` | `/api/search` | Glob or grep search |
| `GET/POST` | `/api/schedule` | Manage scheduled tasks |
| `GET/POST` | `/api/model` | Switch AI model at runtime |
| `GET/POST` | `/api/env` | Switch conda environment |
| `GET/POST` | `/api/projects` | Project CRUD |
| `GET/POST/PATCH/DELETE` | `/api/projects/<pid>/tasks` | Task CRUD |
| `GET/POST/PATCH/DELETE` | `/api/global/tasks` | Global task CRUD |
| `GET` | `/api/config` | Config (secrets masked) |
| `GET` | `/api/tasks` | AI plans + sub-agents + project summary |

## Public API

```python
from ui.api import start_web

start_web(host="127.0.0.1", port=5050, debug=False)
```

## Dependencies

- `agents/codex/api.py` — Agent engine (CodexEngine)
- `tools/codex/api.py` — Tool implementations for direct tool APIs
- `chat_history/api.py` — Project manager + task scheduler
- `config.py` — Central configuration
- `flask` package
