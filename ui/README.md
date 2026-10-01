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
| `GET` | `/api/tools/<name>` | Guarded tool description and parameter schema |
| `POST` | `/api/tools/run` | Guarded direct run for current_time, read_file and list_directory; others use chat |
| `GET` | `/api/files` | Structured, guarded workspace directory listing |
| `POST` | `/api/file/read` | Guarded UTF-8 read of a visible workspace file |
| `POST` | `/api/file/write` | Guarded save of an existing visible workspace file |
| `GET/POST` | `/api/history` | List or create conversations via chat_history.persistence |
| `GET/DELETE` | `/api/history/<id>` | Reopen or delete a conversation |
| `POST` | `/api/shell` | Run shell command |
| `POST` | `/api/search` | Glob or grep search |
| `GET/POST` | `/api/schedule` | Manage scheduled tasks |
| `GET/POST` | `/api/model` | Switch AI model at runtime |
| `GET/POST` | `/api/env` | Switch conda environment |
| `GET/POST` | `/api/projects` | Project CRUD |
| `GET` | `/api/config` | Active config (secrets masked) |
| `GET/POST` | `/api/providers` | Inspect and save DeepSeek/OpenAI credentials, URL, model and chat-completions protocol in `LLMs/.env` (keys are never returned) |
| `POST` | `/api/providers/check` | Check a provider's saved key and URL using its models endpoint |
| `GET/POST` | `/api/profiles` | List masked named API profiles / add a new profile |
| `PUT/DELETE` | `/api/profiles/<id>` | Edit or delete an inactive saved API profile |
| `POST` | `/api/profiles/<id>/activate` | Switch to this profile and project its credentials into the active env settings |
| `POST` | `/api/profiles/<id>/check` | Check a saved profile's key and URL without returning its key |
| `GET` | `/api/knowledge-graph` | Knowledge graph (KGP) |
| `GET` | `/api/reference` | Reference papers (RP) |

## Engine Switching

The UI sends `engine_type` in every chat request. The server uses `resolve_engine()`
(ACP) to create the correct engine with its proper toolset preset:

The **API Settings** tab lists named profiles, including multiple profiles for the
same provider. **Add API** saves without activating; **Use** explicitly switches
the active API and starts a new chat; **Edit** updates the saved profile (blank
key retains the old key). The full key is never returned to the browser. Only
OpenAI-compatible chat completions are supported.
**Files** supports directory navigation and text editing, **Tools** shows schemas
and provides direct read-only actions or a draft chat request, and **History**
reopens durable sessions. New file, tool and history operations dispatch via the
existing v0.2.8 `tools.mcp` and `chat_history.persistence` guardrail envelopes;
no runtime topology is written into their IPP declarations.

- **Copilot**: 86 tools (all registered)
- **Codex**: 19 tools (legacy)
- **Grok**: 42 tools (grok-build preset)
- **Claude**: 42 tools (claude-full preset)

## Public API

```python
from ui import start_web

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
