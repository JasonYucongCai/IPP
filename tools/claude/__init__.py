# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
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
