# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/claude/register.py — Register all Claude-specific tools

Claude Code-specific tools:
  - CLAUDE.md memory tools (read/write/list)
  - Permission management tools (grant/revoke/list)
"""

from __future__ import annotations

import logging

logger = logging.getLogger("codex.tools.claude.register")

_REGISTERED = False
CLAUDE_TOOL_COUNT = 0


def register_all_claude_tools() -> int:
    """Register all Claude-specific tools into the global ToolRegistry.

    Returns the number of tools registered.

    Claude-specific tools:
      - claude_memory_read / claude_memory_write / claude_memory_list
      - claude_grant_permission / claude_revoke_permission / claude_list_permissions
    """
    global _REGISTERED, CLAUDE_TOOL_COUNT
    if _REGISTERED:
        return CLAUDE_TOOL_COUNT

    from tools.copilot.tool_registry import get_tool_registry
    reg = get_tool_registry()

    # ── Memory Tools ──────────────────────────────────────────────────
    from .memory_tools import (
        ClaudeReadMemoryTool, ClaudeWriteMemoryTool, ClaudeListMemoryTool,
    )
    reg.register_many([
        ClaudeReadMemoryTool(),
        ClaudeWriteMemoryTool(),
        ClaudeListMemoryTool(),
    ])

    # ── Permission Tools ──────────────────────────────────────────────
    from .permission_tools import (
        ClaudeGrantPermissionTool, ClaudeRevokePermissionTool,
        ClaudeListPermissionsTool,
    )
    reg.register_many([
        ClaudeGrantPermissionTool(),
        ClaudeRevokePermissionTool(),
        ClaudeListPermissionsTool(),
    ])

    CLAUDE_TOOL_COUNT = 6
    _REGISTERED = True
    logger.info(f"Registered {CLAUDE_TOOL_COUNT} Claude-specific tools")
    return CLAUDE_TOOL_COUNT
