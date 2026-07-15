# mcp/ — Model Context Protocol Client

## Purpose

JSON-RPC 2.0 client for connecting to MCP-compatible external tool servers over stdio. Enables the agent to use tools from external processes (filesystem servers, database servers, etc.).

## Architecture

```
api.py      ← PUBLIC interface (import from here)
__init__.py ← Package init
client.py   ← MCPClient: connect_and_register(), disconnect()
```

## Key Classes

| Class | Role |
|-------|------|
| `MCPClient` | Static methods for connecting/disconnecting MCP servers over stdio |

## Public API

```python
from mcp.api import MCPClient

# Connect to an MCP server and register its tools with the engine
result = MCPClient.connect_and_register(
    engine,                              # CodexEngine instance
    name="filesystem",                   # Logical name (used in tool prefix)
    command="npx -y @modelcontextprotocol/server-filesystem /tmp",
)

# Tools are auto-registered as: mcp__filesystem__<tool_name>
# They appear in the engine's tool list and can be called by the AI

# Disconnect
MCPClient.disconnect(engine, name="filesystem")
```

## Protocol Flow

```
1. initialize     → "jsonrpc":"2.0", protocolVersion, capabilities
2. tools/list     → Discover available tools from the server
3. tools/call     → Invoke a tool with arguments (called by execute_tool)
```

## Dependencies

- `tools/codex/api.py` — TOOL_MAP (lazy import for handler registration)
