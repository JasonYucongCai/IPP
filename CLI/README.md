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
| `/files` | List workspace files |
| `/read <path>` | Read a file directly |
| `/run <cmd>` | Run a shell command directly |
| `/schedule list` | List scheduled tasks |
| `/schedule add <type> <name> <val> <desc>` | Add recurring task |
| `/schedule remove <name>` | Remove a task |
| `/schedule start` | Start background scheduler |
| `/quit` | Exit |

## Dependencies

- `agents/codex/api.py` — CodexEngine for AI chat
- `tools/codex/api.py` — Direct tool access for /read, /files, /run commands
- `chat_history/api.py` — TaskScheduler for /schedule commands
- `config.py` — Central configuration
