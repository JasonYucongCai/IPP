# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/claude/memory_tools.py — Claude Code CLAUDE.md Memory Tools

Tools for reading, writing, and listing CLAUDE.md memory across
the three tiers: user, project, and local.
"""

from __future__ import annotations

import logging
from typing import Any

from tools.copilot.tool_base import BaseTool, ToolContext, ToolResult, PreparedInvocation

logger = logging.getLogger("codex.tools.claude.memory")


class ClaudeReadMemoryTool(BaseTool):
    """Read CLAUDE.md memory content."""

    tool_name = "claude_memory_read"
    display_name = "Read CLAUDE.md Memory"
    tool_reference_name = "claudeMemoryRead"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {
            "tier": {
                "type": "string",
                "enum": ["user", "project", "local", "all"],
                "description": "Which memory tier to read. 'all' returns merged content from all tiers."
            },
        },
        "required": [],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        from agents.claude.memory_claude import ClaudeMemorySystem, MemoryTier

        tier_str = args.get("tier", "all")
        workspace = getattr(ctx, "workspace_root", "") or ""

        memory = ClaudeMemorySystem(workspace_root=workspace)

        if tier_str == "all":
            content = memory.load_all()
            summary = memory.get_summary()
            tiers_info = summary.get("tiers", {})

            result_lines = ["# CLAUDE.md Memory (All Tiers)", ""]
            for t_name, t_info in tiers_info.items():
                status = "✅" if t_info.get("exists") else "❌"
                result_lines.append(f"## {t_name.upper()} Tier {status}")
                if t_info.get("path"):
                    result_lines.append(f"Path: `{t_info['path']}`")
                result_lines.append(f"Size: {t_info.get('size_chars', 0):,} chars")
                result_lines.append("")

            if content:
                result_lines.append("---")
                result_lines.append(content)

            return ToolResult.ok(
                content="\n".join(result_lines),
                tiers=tiers_info,
            )
        else:
            try:
                tier = MemoryTier(tier_str)
            except ValueError:
                return ToolResult.fail(
                    error=f"Invalid tier: {tier_str}. Use: user, project, local, all",
                )

            content = memory.load_tier(tier)
            entry = memory.get_entry(tier)

            if not content.strip():
                return ToolResult.ok(
                    content=f"No {tier_str} CLAUDE.md found.",
                )

            return ToolResult.ok(
                content=f"# {tier_str.upper()} CLAUDE.md\n\n{content}",
                tier=tier_str,
                path=entry.path if entry else "",
                size_chars=len(content),
            )


class ClaudeWriteMemoryTool(BaseTool):
    """Write to CLAUDE.md memory."""

    tool_name = "claude_memory_write"
    display_name = "Write CLAUDE.md Memory"
    tool_reference_name = "claudeMemoryWrite"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {
            "tier": {
                "type": "string",
                "enum": ["user", "project", "local"],
                "description": "Which memory tier to write to. 'project' for project conventions (checked in), 'local' for personal overrides (not checked in), 'user' for global preferences."
            },
            "content": {
                "type": "string",
                "description": "Content to write to the memory tier."
            },
            "mode": {
                "type": "string",
                "enum": ["overwrite", "append"],
                "description": "Write mode: overwrite replaces existing, append adds to the end."
            },
        },
        "required": ["tier", "content"],
    }

    async def prepare_invocation(self, args: dict, ctx: ToolContext) -> PreparedInvocation:
        """Ask for confirmation before writing memory."""
        tier = args.get("tier", "project")
        content_preview = args.get("content", "")[:100]
        return PreparedInvocation(
            requires_approval=True,
            approval_prompt=f"Write to {tier} CLAUDE.md?",
            confirmation_message=(
                f"## Writing to {tier.upper()} CLAUDE.md\n\n"
                f"```\n{content_preview}...\n```\n\n"
                f"Total: {len(args.get('content', ''))} chars"
            ),
        )

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        from agents.claude.memory_claude import ClaudeMemorySystem, MemoryTier

        tier_str = args["tier"]
        content = args["content"]
        mode = args.get("mode", "overwrite")
        workspace = getattr(ctx, "workspace_root", "") or ""

        try:
            tier = MemoryTier(tier_str)
        except ValueError:
            return ToolResult.fail(
                error=f"Invalid tier: {tier_str}. Use: user, project, local",
            )

        memory = ClaudeMemorySystem(workspace_root=workspace)

        if mode == "append":
            success = memory.append_to_tier(tier, content)
        else:
            success = memory.save_tier(tier, content)

        if success:
            return ToolResult.ok(
                content=f"✅ Saved to {tier_str} CLAUDE.md ({len(content)} chars)",
                tier=tier_str, mode=mode, size_chars=len(content),
            )
        else:
            return ToolResult.fail(
                error=f"Failed to save to {tier_str} CLAUDE.md",
            )


class ClaudeListMemoryTool(BaseTool):
    """List CLAUDE.md memory status across all tiers."""

    tool_name = "claude_memory_list"
    display_name = "List CLAUDE.md Memory"
    tool_reference_name = "claudeMemoryList"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {},
        "required": [],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        from agents.claude.memory_claude import ClaudeMemorySystem

        workspace = getattr(ctx, "workspace_root", "") or ""
        memory = ClaudeMemorySystem(workspace_root=workspace)
        summary = memory.get_summary()

        lines = ["# CLAUDE.md Memory Status", ""]
        for tier_name, info in summary.get("tiers", {}).items():
            exists = "✅ Loaded" if info.get("exists") else "❌ Not found"
            lines.append(f"## {tier_name.upper()}: {exists}")
            if info.get("path"):
                lines.append(f"- Path: `{info['path']}`")
            lines.append(f"- Size: {info.get('size_chars', 0):,} chars")
            lines.append("")

        return ToolResult.ok(
            content="\n".join(lines),
        )
