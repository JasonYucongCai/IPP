# mcp/ — Model Context Protocol (MCP) Client

## Purpose

JSON-RPC 2.0 client for connecting to MCP-compatible external tool servers over stdio.
Part of the IPP protocol ecosystem: MCP tools are IPPs that any engine (Copilot, Codex,
Grok, Claude) can discover and call through the unified ToolRegistry.

## Architecture

```
api.py      ← PUBLIC interface (import from here)
__init__.py ← Package init
client.py   ← MCPClient: connect_and_register(), disconnect()
discovery.py ← McpDiscovery: server discovery from workspace configs
```

## Key Classes

| Class | Role |
|-------|------|
| `MCPClient` | JSON-RPC 2.0 stdio client — connect, list tools, call tools, disconnect |
| `McpDiscovery` | Scans workspace for `.mcp.json` and discovers available servers |
| `McpServerDefinition` | Dataclass for MCP server configuration (command, args, env) |

## Public API

```python
from mcp.api import MCPClient, McpDiscovery

# Connect to an MCP server and register its tools with any engine
result = MCPClient.connect_and_register(
    engine,                              # Any engine (Copilot, Codex, Grok, Claude)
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

## IPP Integration

MCP is the Model Context Protocol layer in the IPP stack:
- **MCP → tools/api.py** — Tools are registered in the global ToolRegistry
- **ACP → agents/api.py** — Engines discover tools via `get_engine_tools()`
- **KGP → knowledge_graph/api.py** — Knowledge graph queries
- **RP → reference/api.py** — Reference paper management

## Dependencies

- `tools/api.py` — ToolRegistry for registration (lazy import)
- `agents/api.py` — Any IPP engine supports MCP tool loading
