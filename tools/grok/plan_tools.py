# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/grok/plan_tools.py — EnterPlanMode & ExitPlanMode Tools (Grok-style)

Ported from Rust: xai-grok-tools/implementations/grok_build/enter_plan_mode.rs
                                and exit_plan_mode.rs

These tools implement a structured plan-approve-execute workflow:
  1. Agent calls enter_plan_mode — creates a structured plan
  2. Plan is presented to user for approval
  3. User approves → agent calls exit_plan_mode
  4. Agent executes the approved plan

This is more structured than the simple "plan" tool — it creates a gating
mechanism where execution cannot proceed without explicit approval.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from tools.copilot.tool_base import BaseTool, ToolContext, ToolResult


class EnterPlanModeTool(BaseTool):
    """Enter structured planning mode.

    Creates a plan with discrete steps that must be approved before execution.
    The agent switches to plan-only mode until exit_plan_mode is called.

    Ported from: Grok's enter_plan_mode tool.
    """

    tool_name = "enter_plan_mode"
    display_name = "Enter Plan Mode"
    tool_reference_name = "enterPlanMode"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {
            "plan_title": {
                "type": "string",
                "description": "Brief title for the plan (e.g., 'Implement user authentication')",
            },
            "plan_description": {
                "type": "string",
                "description": "Overview of what the plan aims to accomplish and why.",
            },
            "steps": {
                "type": "array",
                "description": "Ordered list of plan steps. Each step should be a concrete, verifiable action.",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {
                            "type": "string",
                            "description": "Short title for this step",
                        },
                        "description": {
                            "type": "string",
                            "description": "What needs to be done for this step",
                        },
                        "verification": {
                            "type": "string",
                            "description": "How to verify this step is complete (e.g., 'tests pass', 'file exists')",
                        },
                        "depends_on": {
                            "type": "array",
                            "description": "Indexes of steps this depends on (0-based)",
                            "items": {"type": "integer"},
                        },
                        "estimated_tokens": {
                            "type": "integer",
                            "description": "Estimated tokens needed for this step",
                        },
                    },
                    "required": ["title", "description"],
                },
                "minItems": 1,
            },
            "risk_areas": {
                "type": "array",
                "description": "Potential risks or challenges",
                "items": {"type": "string"},
            },
            "rollback_plan": {
                "type": "string",
                "description": "How to undo changes if something goes wrong",
            },
        },
        "required": ["plan_title", "steps"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        plan_title = args.get("plan_title", "Untitled Plan")
        plan_description = args.get("plan_description", "")
        steps = args.get("steps", [])
        risk_areas = args.get("risk_areas", [])
        rollback_plan = args.get("rollback_plan", "")

        plan_id = uuid.uuid4().hex[:8]

        # Build a nicely formatted plan
        lines = [
            f"# 📋 Plan: {plan_title}",
            f"**Plan ID**: `{plan_id}`",
            f"**Status**: ⏳ Pending Approval",
            "",
        ]
        if plan_description:
            lines.append(f"## Overview\n{plan_description}\n")

        lines.append("## Steps")
        for i, step in enumerate(steps, 1):
            title = step.get("title", f"Step {i}")
            desc = step.get("description", "")
            verification = step.get("verification", "")
            deps = step.get("depends_on", [])
            est_tokens = step.get("estimated_tokens", 0)

            lines.append(f"\n### Step {i}: {title}")
            lines.append(f"- **Description**: {desc}")
            if verification:
                lines.append(f"- **Verification**: {verification}")
            if deps:
                dep_names = [f"Step {d+1}" for d in deps]
                lines.append(f"- **Depends on**: {', '.join(dep_names)}")
            if est_tokens:
                lines.append(f"- **Est. tokens**: {est_tokens}")

        if risk_areas:
            lines.append("\n## ⚠️ Risks")
            for risk in risk_areas:
                lines.append(f"- {risk}")

        if rollback_plan:
            lines.append(f"\n## 🔄 Rollback Plan\n{rollback_plan}")

        lines.append(f"\n---\n⏳ **Awaiting user approval.** The plan will not be executed until `exit_plan_mode` is called with approval.")

        plan_text = "\n".join(lines)

        # Store plan in metadata for exit_plan_mode to reference
        ctx.metadata["active_plan"] = {
            "plan_id": plan_id,
            "title": plan_title,
            "steps": steps,
            "approved": False,
        }

        return ToolResult.ok(
            content=plan_text,
            metadata={"plan_id": plan_id, "step_count": len(steps)},
        )


class ExitPlanModeTool(BaseTool):
    """Exit planning mode with user approval.

    Called after the user has reviewed and approved the plan.
    Switches the agent back to execution mode.

    Ported from: Grok's exit_plan_mode tool.
    """

    tool_name = "exit_plan_mode"
    display_name = "Exit Plan Mode"
    tool_reference_name = "exitPlanMode"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {
            "plan_id": {
                "type": "string",
                "description": "The plan ID from enter_plan_mode to exit.",
            },
            "approved": {
                "type": "boolean",
                "description": "Whether the user approved the plan. If false, the plan is rejected.",
            },
            "user_feedback": {
                "type": "string",
                "description": "Any feedback or modifications requested by the user.",
            },
            "modifications": {
                "type": "array",
                "description": "Modified steps based on user feedback.",
                "items": {
                    "type": "object",
                    "properties": {
                        "step_index": {"type": "integer", "description": "0-based step index"},
                        "new_title": {"type": "string"},
                        "new_description": {"type": "string"},
                    },
                },
            },
        },
        "required": ["plan_id", "approved"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        plan_id = args.get("plan_id", "")
        approved = args.get("approved", False)
        user_feedback = args.get("user_feedback", "")
        modifications = args.get("modifications", [])

        active_plan = ctx.metadata.get("active_plan", {})

        if not approved:
            rejection_msg = f"# ❌ Plan Rejected\n**Plan ID**: `{plan_id}`\n"
            if user_feedback:
                rejection_msg += f"\n**Feedback**: {user_feedback}\n"
            rejection_msg += "\nReturning to agent mode. Please create a new plan addressing the feedback."
            ctx.metadata.pop("active_plan", None)
            return ToolResult.ok(content=rejection_msg)

        # Approved — enter execution mode
        lines = [
            f"# ✅ Plan Approved",
            f"**Plan ID**: `{plan_id}`",
            f"**Status**: 🚀 Ready for Execution",
            "",
            "The plan has been approved. Proceed with executing the steps in order.",
            "Use `manage_todo_list` to track progress through each step.",
            "Use `update_goal` if this is part of a larger multi-session project.",
            "",
            "## Execution Guidelines",
            "- Execute steps in order, respecting dependencies",
            "- Verify each step using the verification criteria before moving on",
            "- If a step fails, pause and report before continuing",
            "- Update the plan status after each completed step",
        ]

        if user_feedback:
            lines.insert(3, f"\n**User Feedback**: {user_feedback}")

        if modifications:
            lines.append("\n## Modified Steps")
            for mod in modifications:
                idx = mod.get("step_index", -1)
                new_title = mod.get("new_title", "")
                new_desc = mod.get("new_description", "")
                lines.append(f"- Step {idx + 1}: **{new_title}** — {new_desc}")

        # Update plan state
        if active_plan:
            active_plan["approved"] = True
            ctx.metadata["active_plan"] = active_plan

        return ToolResult.ok(
            content="\n".join(lines),
            metadata={"plan_id": plan_id, "approved": True},
        )


class GetPlanStatusTool(BaseTool):
    """Get the current status of the active plan.

    Read-only tool that shows plan progress without modifying anything.
    """

    tool_name = "get_plan_status"
    display_name = "Get Plan Status"
    tool_reference_name = "getPlanStatus"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {
            "plan_id": {
                "type": "string",
                "description": "Plan ID to check. Omit to get the active plan.",
            },
        },
        "required": [],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        active_plan = ctx.metadata.get("active_plan")

        if not active_plan:
            return ToolResult.ok(content="No active plan. Use `enter_plan_mode` to create one.")

        title = active_plan.get("title", "Untitled")
        plan_id = active_plan.get("plan_id", "?")
        approved = active_plan.get("approved", False)
        steps = active_plan.get("steps", [])

        status_icon = "✅ Approved" if approved else "⏳ Pending Approval"
        lines = [
            f"# 📋 Plan Status: {title}",
            f"**ID**: `{plan_id}`",
            f"**Status**: {status_icon}",
            f"**Steps**: {len(steps)}",
            "",
            "## Steps",
        ]
        for i, step in enumerate(steps):
            title_s = step.get("title", f"Step {i+1}")
            status = step.get("status", "⏳ Pending")
            lines.append(f"{i+1}. [{status}] {title_s}")

        return ToolResult.ok(content="\n".join(lines))
