# ui/ — Web Interface

## Purpose

Flask-based web server providing a REST API and a single-page application (SPA) for
interacting with all 4 AI engines (Copilot, Codex, Grok, Claude) through the IPP
ACP/MCP dispatch layer. The frontend is vanilla JavaScript with no framework dependencies.

## Architecture

```
api.py          ← PUBLIC interface (import from here)
__init__.py     ← Package init
web_server.py   ← Flask app with REST API routes + SPA serving
templates/
  index.html    ← SPA: chat, files, tools catalog, engines panel, KG, references
```

## REST API Endpoints

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/` | Serve SPA |
| `POST` | `/api/chat` | Send message → AI response (supports `engine_type` for ACP dispatch) |
| `POST` | `/api/reset` | Clear conversation |
| `GET/POST` | `/api/engine` | List / switch engines (ACP discovery) |
| `GET` | `/api/tools` | Tool catalog (MCP query) |
| `GET` | `/api/files` | List workspace directory |
| `POST` | `/api/file/read` | Read file contents |
| `POST` | `/api/file/write` | Write/save file |
| `POST` | `/api/shell` | Run shell command |
| `POST` | `/api/search` | Glob or grep search |
| `GET/POST` | `/api/schedule` | Manage scheduled tasks |
| `GET/POST` | `/api/model` | Switch AI model at runtime |
| `GET/POST` | `/api/env` | Switch conda environment |
| `GET/POST` | `/api/projects` | Project CRUD |
| `GET` | `/api/config` | Config (secrets masked) |
| `GET` | `/api/knowledge-graph` | Knowledge graph (KGP) |
| `GET` | `/api/reference` | Reference papers (RP) |

## Engine Switching

The UI sends `engine_type` in every chat request. The server uses `resolve_engine()`
(ACP) to create the correct engine with its proper toolset preset:

- **Copilot**: 86 tools (all registered)
- **Codex**: 19 tools (legacy)
- **Grok**: 42 tools (grok-build preset)
- **Claude**: 42 tools (claude-full preset)

## Public API

```python
from ui.api import start_web

start_web(host="127.0.0.1", port=5050, debug=False)
```

## Dependencies

- `agents/api.py` — ACP engine resolver
- `tools/api.py` — MCP tool dispatch
- `chat_history/api.py` — Project manager + task scheduler
- `knowledge_graph/api.py` — KGP knowledge graph
- `reference/api.py` — RP reference papers
- `config.py` — Central configuration
- `flask` package
