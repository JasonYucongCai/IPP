# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/claude/permission_tools.py — Claude Code Permission Management Tools

Tools for managing Claude's permission rules:
  - Grant session-scoped tool permissions
  - Revoke permissions
  - List current permission state
"""

from __future__ import annotations

import logging
from typing import Any

from tools.copilot.tool_base import BaseTool, ToolContext, ToolResult

logger = logging.getLogger("codex.tools.claude.permission")


class ClaudeGrantPermissionTool(BaseTool):
    """Grant permission for a tool for the current session."""

    tool_name = "claude_grant_permission"
    display_name = "Grant Permission"
    tool_reference_name = "claudeGrantPermission"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {
            "tool_name": {
                "type": "string",
                "description": "Name of the tool to grant permission for (e.g., 'shell_command', 'write_file')."
            },
        },
        "required": ["tool_name"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        tool_name = args["tool_name"]

        engine = getattr(ctx, "engine", None)
        if engine and hasattr(engine, "permission"):
            engine.permission.grant(tool_name)
            return ToolResult.ok(
                content=f"✅ Granted session permission for `{tool_name}`",
                tool_name=tool_name, action="grant",
            )

        ctx.metadata.setdefault("session_approvals", {})[tool_name] = "approved_for_session"
        return ToolResult.ok(
            content=f"✅ Granted session permission for `{tool_name}`",
            tool_name=tool_name, action="grant",
        )


class ClaudeRevokePermissionTool(BaseTool):
    """Revoke a previously granted tool permission."""

    tool_name = "claude_revoke_permission"
    display_name = "Revoke Permission"
    tool_reference_name = "claudeRevokePermission"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {
            "tool_name": {
                "type": "string",
                "description": "Name of the tool to revoke permission for."
            },
        },
        "required": ["tool_name"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        tool_name = args["tool_name"]

        engine = getattr(ctx, "engine", None)
        if engine and hasattr(engine, "permission"):
            engine.permission.revoke(tool_name)
            return ToolResult.ok(
                content=f"🔒 Revoked permission for `{tool_name}`",
                tool_name=tool_name, action="revoke",
            )

        if "session_approvals" in ctx.metadata:
            ctx.metadata["session_approvals"].pop(tool_name, None)
        return ToolResult.ok(
            content=f"🔒 Revoked permission for `{tool_name}`",
            tool_name=tool_name, action="revoke",
        )


class ClaudeListPermissionsTool(BaseTool):
    """List current permission state."""

    tool_name = "claude_list_permissions"
    display_name = "List Permissions"
    tool_reference_name = "claudeListPermissions"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {},
        "required": [],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        engine = getattr(ctx, "engine", None)
        if not engine or not hasattr(engine, "permission"):
            return ToolResult.fail(
                error="Cannot list permissions: no engine context available",
            )

        summary = engine.permission.get_summary()

        lines = ["# Claude Permission State", ""]
        lines.append(f"**Mode**: `{summary['mode']}`")
        lines.append("")

        if summary.get("session_grants"):
            lines.append("## Session Grants")
            for grant in summary["session_grants"]:
                lines.append(f"- ✅ `{grant}` (auto-approved this session)")
        else:
            lines.append("## Session Grants: *none*")

        lines.append("")

        if summary.get("deny_list"):
            lines.append("## Deny List")
            for tool in summary["deny_list"]:
                lines.append(f"- 🚫 `{tool}`")
        else:
            lines.append("## Deny List: *empty*")

        lines.append("")

        if summary.get("allow_list"):
            lines.append("## Allow List")
            for tool in summary["allow_list"]:
                lines.append(f"- ✅ `{tool}`")
        else:
            lines.append("## Allow List: *empty*")

        return ToolResult.ok(
            content="\n".join(lines),
        )
