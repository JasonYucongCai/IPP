# CLI/ — Terminal Interface

## Purpose

Command-line interface for Codex Local. Provides interactive REPL mode, one-shot task execution, and slash commands for quick actions.

## Architecture

```
api.py      ← PUBLIC interface (import from here)
__init__.py ← Package init
cli.py      ← Interactive mode, one-shot runner, banner, help text
```

## Public API

```python
from CLI.api import interactive_mode, run_one_shot, print_banner, help_text

# Run interactive REPL
interactive_mode()

# Run single task and exit
run_one_shot("create a python file src/utils.py with helper functions")

# Show banner
print_banner()

# Show help
help_text()
```

## Slash Commands (in interactive mode)

| Command | Description |
|---------|-------------|
| `/help` | Show all commands |
| `/config` | Display config (API key masked) |
| `/reset` | Clear conversation history |
| `/engine <id>` | Switch engine (copilot/codex/grok/claude) |
| `/files` | List workspace files |
| `/read <path>` | Read a file directly |
| `/run <cmd>` | Run a shell command directly |
| `/schedule list` | List scheduled tasks |
| `/schedule add <type> <name> <val> <desc>` | Add recurring task |
| `/schedule remove <name>` | Remove a task |
| `/schedule start` | Start background scheduler |
| `/kg` | Open knowledge graph |
| `/ref` | Open reference papers |
| `/quit` | Exit |

## Engines Supported

The CLI uses the IPP ACP layer (`agents/api.py`). All 4 engines are available:

| Engine | CLI Switch | Preset |
|--------|-----------|--------|
| ⚡ Copilot | `/engine copilot` | Default (86 tools) |
| 🛠 Codex | `/engine codex` | Legacy (19 tools) |
| 🚀 Grok | `/engine grok` | grok-build (42 tools) |
| 🧠 Claude | `/engine claude` | claude-full (42 tools) |

## Dependencies

- `agents/api.py` — ACP engine resolver (`resolve_engine()`)
- `tools/api.py` — MCP tool dispatch + per-engine tool catalog
- `chat_history/api.py` — TaskScheduler for /schedule commands
- `knowledge_graph/api.py` — KGP for /kg
- `reference/api.py` — RP for /ref
- `config.py` — Central configuration
