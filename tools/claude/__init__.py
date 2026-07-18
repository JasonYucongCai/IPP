"""
tools/claude/__init__.py — Claude Code Tools

Claude-specific tools for the unified ToolRegistry.
These tools expose Claude Code's unique features:
  - CLAUDE.md memory management
  - Permission rule management
  - Hook configuration
  - Claude-specific session management
"""

from .register import register_all_claude_tools, CLAUDE_TOOL_COUNT
from .memory_tools import (
    ClaudeReadMemoryTool, ClaudeWriteMemoryTool,
    ClaudeListMemoryTool,
)
from .permission_tools import (
    ClaudeGrantPermissionTool, ClaudeRevokePermissionTool,
    ClaudeListPermissionsTool,
)

__all__ = [
    "register_all_claude_tools", "CLAUDE_TOOL_COUNT",
    "ClaudeReadMemoryTool", "ClaudeWriteMemoryTool", "ClaudeListMemoryTool",
    "ClaudeGrantPermissionTool", "ClaudeRevokePermissionTool",
    "ClaudeListPermissionsTool",
]
