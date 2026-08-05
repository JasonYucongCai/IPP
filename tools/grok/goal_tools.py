# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/grok/goal_tools.py — UpdateGoal & GetGoalStatus Tools (Grok-style)

Ported from Rust: xai-grok-tools/implementations/grok_build/update_goal.rs

Provides structured goal tracking tools that work with GoalManager.
Goals are persistent across sessions and help manage large multi-session
projects with token budgets, verification stages, and continuations.
"""

from __future__ import annotations

import uuid
from typing import Any

from tools.copilot.tool_base import BaseTool, ToolContext, ToolResult


class UpdateGoalTool(BaseTool):
    """Create or update a structured goal for multi-session task tracking.

    Goals provide:
      - Token budgets to prevent runaway sessions
      - Verification stages (self-check → test → user review)
      - Continuation directives for resuming across sessions
      - Completion criteria and failure conditions

    Ported from: Grok's update_goal tool.
    """

    tool_name = "update_goal"
    display_name = "Update Goal"
    tool_reference_name = "updateGoal"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {
            "goal_id": {
                "type": "string",
                "description": "Existing goal ID to update. Omit to create a new goal.",
            },
            "title": {
                "type": "string",
                "description": "Goal title. Required for new goals.",
            },
            "description": {
                "type": "string",
                "description": "Detailed description of what the goal aims to accomplish.",
            },
            "status": {
                "type": "string",
                "enum": ["pending", "in_progress", "blocked", "verifying", "completed", "failed", "cancelled"],
                "description": "Current goal status.",
            },
            "verification_stage": {
                "type": "string",
                "enum": ["not_started", "self_check", "testing", "user_review", "completed"],
                "description": "Current verification stage.",
            },
            "token_budget": {
                "type": "integer",
                "description": "Maximum tokens to spend on this goal. 0 = unlimited.",
            },
            "max_tool_rounds": {
                "type": "integer",
                "description": "Maximum tool-calling rounds for this goal. 0 = unlimited.",
            },
            "completion_criteria": {
                "type": "array",
                "description": "List of criteria that must be met for this goal to be considered complete.",
                "items": {"type": "string"},
            },
            "failure_conditions": {
                "type": "array",
                "description": "Conditions that would indicate this goal has failed.",
                "items": {"type": "string"},
            },
            "continuation_directive": {
                "type": "string",
                "description": "Instructions for the next session when resuming work on this goal.",
            },
            "next_goal_id": {
                "type": "string",
                "description": "ID of the next goal to chain after this one completes.",
            },
            "parent_goal_id": {
                "type": "string",
                "description": "Parent goal ID for nested/sub-goals.",
            },
            "verification_notes": {
                "type": "string",
                "description": "Notes about verification status, blockers, or progress.",
            },
            "tags": {
                "type": "array",
                "description": "Tags for categorizing this goal.",
                "items": {"type": "string"},
            },
        },
        "required": [],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        goal_id = args.get("goal_id", "")
        title = args.get("title", "")
        is_new = not goal_id

        if is_new and not title:
            return ToolResult.fail("Must provide 'title' when creating a new goal.")

        # Build response
        if is_new:
            goal_id = uuid.uuid4().hex[:8]

        status = args.get("status", "in_progress" if is_new else None)
        verification_stage = args.get("verification_stage", "not_started" if is_new else None)

        lines = [
            f"# {'🆕 New' if is_new else '📝 Updated'} Goal",
            f"**ID**: `{goal_id}`",
            f"**Title**: {title or '(unchanged)'}",
        ]

        if "description" in args:
            lines.append(f"\n{args['description']}")

        if status:
            status_icons = {
                "pending": "⏳", "in_progress": "🔄", "blocked": "🚫",
                "verifying": "🔍", "completed": "✅", "failed": "❌",
                "cancelled": "✖️",
            }
            icon = status_icons.get(status, "")
            lines.append(f"\n**Status**: {icon} {status}")

        if verification_stage:
            lines.append(f"**Verification**: {verification_stage}")

        budget_parts = []
        if "token_budget" in args and args["token_budget"]:
            budget_parts.append(f"Token budget: {args['token_budget']:,}")
        if "max_tool_rounds" in args and args["max_tool_rounds"]:
            budget_parts.append(f"Max rounds: {args['max_tool_rounds']}")
        if budget_parts:
            lines.append(f"**Budgets**: {', '.join(budget_parts)}")

        if args.get("completion_criteria"):
            lines.append("\n## ✅ Completion Criteria")
            for c in args["completion_criteria"]:
                lines.append(f"- {c}")

        if args.get("failure_conditions"):
            lines.append("\n## ⚠️ Failure Conditions")
            for c in args["failure_conditions"]:
                lines.append(f"- {c}")

        if args.get("continuation_directive"):
            lines.append(f"\n## 🔄 Continuation\n{args['continuation_directive']}")

        if args.get("verification_notes"):
            lines.append(f"\n## 📝 Notes\n{args['verification_notes']}")

        if args.get("tags"):
            lines.append(f"\n**Tags**: {', '.join(args['tags'])}")

        return ToolResult.ok(
            content="\n".join(lines),
            metadata={
                "goal_id": goal_id,
                "is_new": is_new,
                "title": title,
                "status": status,
            },
        )


class GetGoalStatusTool(BaseTool):
    """Get the status of tracked goals.

    Read-only tool that shows goal progress, budgets, and verification status.
    """

    tool_name = "get_goal_status"
    display_name = "Get Goal Status"
    tool_reference_name = "getGoalStatus"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {
            "goal_id": {
                "type": "string",
                "description": "Specific goal ID. Omit to show all goals.",
            },
            "show_completed": {
                "type": "boolean",
                "description": "Include completed goals in the output. Default: false.",
            },
        },
        "required": [],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        goal_id = args.get("goal_id", "")
        show_completed = args.get("show_completed", False)

        # Goals are managed by the engine's GoalManager
        # Here we provide a lightweight status display
        if goal_id:
            lines = [
                f"# 📊 Goal Status: `{goal_id}`",
                "",
                "Goal tracking is managed by the GrokEngine's GoalManager.",
                "Use `update_goal` to modify goal state.",
                "",
                "To see all goals, omit the `goal_id` parameter.",
            ]
        else:
            lines = [
                "# 📊 Goal Status",
                "",
                "Goal tracking is managed by the GrokEngine's GoalManager.",
                "Active goals are displayed above in the system context.",
                "",
                "Use `update_goal` to create or modify goals.",
                "Use `get_goal_status <goal_id>` to see a specific goal.",
            ]

        return ToolResult.ok(content="\n".join(lines))
