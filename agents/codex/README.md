# agents/codex/ — Codex Agent Engine

## Purpose

The core agentic loop powering Codex Local. This module contains the production-grade AI agent that calls tools autonomously to complete user tasks.

## Architecture

```
api.py          ← PUBLIC interface (import from here)
__init__.py     ← Package init (re-exports from api)
engine.py       ← CodexEngine: agentic loop, system prompt, context compaction, MCP bridge
```

## Key Classes

| Class | Role |
|-------|------|
| `CodexEngine` | Main agent — runs the tool-calling loop, manages conversation history, compacts context, registers MCP tools |
| `ToolCallEvent` | Dataclass emitted during streaming — carries tool call args, results, text, errors |
| `ApprovalDecision` | Enum for session-scoped approval caching (APPROVED/DENIED/PENDING) |
| `TurnContext` | Per-turn state: turn ID, tools called, token usage, approvals |

## Public API

```python
from agents.codex.api import CodexEngine, ToolCallEvent, ApprovalDecision, TurnContext

engine = CodexEngine(model="deepseek-v4-flash")
engine.chat("Create a hello.py file")        # Returns final text
engine.chat_stream("Create a hello.py file")  # Generator yielding ToolCallEvents
engine.reset()                                 # Clear session
engine.load_mcp_server("my-server", command="npx -y @modelcontextprotocol/server-filesystem")  # Connect MCP
```

## Dependencies

- `LLMs/deepseek/api.py` — LLM provider
- `tools/codex/api.py` — Tool definitions and dispatch
- `mcp/api.py` — MCP client (lazy)
- `config.py` — Central configuration

## Design Pattern

The agentic loop (matching Rust `ModelClient::stream()`):
1. Add system prompt (first message only)
2. Truncate old tool results to save context
3. Add user message → call LLM → parse response
4. If tool calls → dispatch via `execute_tool()` → feed results back → loop
5. If text → return to user
6. Auto-compact context if under 200K token threshold
