# tools/codex/ — 19-Tool Suite

## Purpose

All AI agent tools: definitions (OpenAI function-calling JSON Schema), implementations, and the central dispatch table. This is what makes the agent capable of reading files, running commands, searching code, spawning sub-agents, and more.

## Architecture

```
api.py        ← PUBLIC interface (import from here — 30+ symbols)
__init__.py   ← Package init (re-exports from api)
tools.py      ← 19 tool definitions + implementations + TOOL_MAP dispatcher
```

## Tools Inventory

| # | Tool | Category | Description |
|---|------|----------|-------------|
| 1 | `read_file` | 📁 File I/O | Read file with encoding detection, line numbers |
| 2 | `write_file` | 📁 File I/O | Write/create file with .bak backup + diff |
| 3 | `list_directory` | 📁 File I/O | List dir with sizes, timestamps, type icons |
| 4 | `apply_patch` | 📁 File I/O | Apply unified diff via difflib or shell fallback |
| 5 | `search_files` | 🔍 Search | Glob search, up to 100 results |
| 6 | `grep_search` | 🔍 Search | Regex content search with context lines |
| 7 | `shell_command` | 💻 System | Execute shell, 30s timeout, blocks destructive |
| 8 | `view_image` | 🖼️ Media | Read image, detect dimensions, base64 encode |
| 9 | `current_time` | 🕐 Utility | Local, UTC, ISO 8601, Unix, weekday |
| 10 | `plan` | 📋 Planning | Task plan with step IDs, statuses, dependencies |
| 11 | `request_user_input` | 👤 Interaction | Ask user a question with choices |
| 12 | `spawn_agent` | 🤖 Multi-Agent | Create parallel sub-agent |
| 13 | `wait_agent` | 🤖 Multi-Agent | Wait for sub-agent result (timeout 1-600s) |
| 14 | `list_agents` | 🤖 Multi-Agent | List all sub-agents with status/runtime |
| 15 | `cancel_agent` | 🤖 Multi-Agent | Cancel a running sub-agent |
| 16 | `send_notification` | 📲 Push | Push notification via Pushover |
| 17 | `memory_read` | 🧠 Memory | Read from persistent key-value store |
| 18 | `memory_write` | 🧠 Memory | Write to persistent JSON memory with TTL |
| 19 | `web_search` | 🌐 Web | DuckDuckGo search or URL fetch |

## Public API

```python
from tools.codex.api import (
    TOOLS, TOOL_MAP, execute_tool,
    tool_read_file, tool_write_file, tool_shell_command,
    tool_search_files, tool_grep_search, tool_web_search,
    get_plans, get_sub_agents, get_pending_questions,
)

# Direct tool usage
result = tool_read_file(path="src/main.py", start_line=1)

# Through dispatcher
result = execute_tool("read_file", {"path": "src/main.py", "start_line": 1})
```

## Dependencies

- `config.py` — Workspace root, API keys for notifications
- `agents/codex/api.py` — Lazy import in `tool_spawn_agent()` (avoiding circular import)

## Tool Dispatch Flow

```
AI returns tool_call → chat_stream() loop → execute_tool(name, args)
    → TOOL_MAP[name] → tool_function(**args) → string result
    → result fed back to AI in next API call
```
