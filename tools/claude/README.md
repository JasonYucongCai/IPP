# tools/claude/ — Claude-Specific Tools

Claude Code specific tools for memory and permission management. 6 tools across 2 categories.

## Tool Catalog

### Memory Tools (`memory_tools.py`)
| Tool | Description |
|------|-------------|
| `claude_memory_read` | Read CLAUDE.md memory from user, project, or local tiers. Returns merged content from all tiers. |
| `claude_memory_write` | Write or update CLAUDE.md memory. Supports overwrite and append modes. |
| `claude_memory_list` | List status of all CLAUDE.md memory tiers (exists, size, path). |

### Permission Tools (`permission_tools.py`)
| Tool | Description |
|------|-------------|
| `claude_grant_permission` | Grant session-scoped permission for a tool (auto-approved for the rest of the session). |
| `claude_revoke_permission` | Revoke a previously granted session-scoped permission. |
| `claude_list_permissions` | List current permission state: mode, session grants, deny list, allow list. |

## Registration

All tools are registered into the global `ToolRegistry` via `register_all_claude_tools()`,
which is called automatically at startup by `tools/api.py`. Tools are scoped to the
`claude` category and available to the Claude engine through its toolset presets.

## IPP Integration

These tools bridge Claude's CLAUDE.md memory system and permission checker into the
MCP (Model Context Protocol) layer, allowing the Claude engine to manage its own state
through the same tool dispatch system used by all other engines.

## Dependencies

- `agents/claude/memory_claude.py` — ClaudeMemorySystem for read/write operations
- `tools/copilot/tool_base.py` — BaseTool, ToolContext, ToolResult
