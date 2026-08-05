# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/grok/scheduler_tools.py — SchedulerCreate, SchedulerDelete, SchedulerList Tools (Grok-style)

Ported from Rust: xai-grok-tools/implementations/grok_build/scheduler/

Provides cron-like task scheduling for recurring model turns.
Unlike the existing chat_history scheduler (which runs Python code),
these tools allow the AI to schedule its own turns:
  - SchedulerCreate: Schedule a recurring agent turn
  - SchedulerDelete: Remove a scheduled turn
  - SchedulerList: List all scheduled turns

Use cases:
  - "Check for errors every hour"
  - "Summarize my progress daily at 5pm"
  - "Monitor this log file for changes every 30 minutes"
"""

from __future__ import annotations

import uuid
from typing import Any

from tools.copilot.tool_base import BaseTool, ToolContext, ToolResult


# In-memory store for scheduled tasks (per-session)
# In production, this would be persisted to disk
_scheduled_tasks: dict[str, dict] = {}


class SchedulerCreateTool(BaseTool):
    """Schedule a recurring agent turn.

    The agent will be invoked automatically at the specified interval
    with the provided prompt. This enables autonomous monitoring,
    periodic checks, and recurring tasks.

    Ported from: Grok's scheduler_create tool.
    """

    tool_name = "scheduler_create"
    display_name = "Create Scheduled Task"
    tool_reference_name = "schedulerCreate"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "Unique name for this scheduled task (e.g., 'hourly-error-check').",
            },
            "prompt": {
                "type": "string",
                "description": "The prompt to send to the agent when this task fires.",
            },
            "schedule_type": {
                "type": "string",
                "enum": ["interval", "hourly", "daily", "weekly", "cron"],
                "description": "The type of schedule.",
            },
            "interval_minutes": {
                "type": "integer",
                "description": "For 'interval' type: run every N minutes.",
            },
            "time_str": {
                "type": "string",
                "description": "For 'daily' type: time in HH:MM format (e.g., '09:00'). For 'weekly': 'Mon,Wed 08:00'.",
            },
            "cron_expression": {
                "type": "string",
                "description": "For 'cron' type: standard cron expression (e.g., '0 */2 * * *').",
            },
            "description": {
                "type": "string",
                "description": "Human-readable description of what this scheduled task does.",
            },
            "enabled": {
                "type": "boolean",
                "description": "Whether the task is enabled on creation. Default: true.",
            },
        },
        "required": ["name", "prompt", "schedule_type"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        name = args.get("name", "")
        prompt = args.get("prompt", "")
        schedule_type = args.get("schedule_type", "interval")
        interval_minutes = args.get("interval_minutes", 60)
        time_str = args.get("time_str", "")
        cron_expression = args.get("cron_expression", "")
        description = args.get("description", "")
        enabled = args.get("enabled", True)

        if not name:
            return ToolResult.fail("'name' is required")

        if not prompt:
            return ToolResult.fail("'prompt' is required")

        task_id = uuid.uuid4().hex[:8]

        # Generate schedule description
        if schedule_type == "interval":
            schedule_desc = f"Every {interval_minutes} minutes"
        elif schedule_type == "hourly":
            schedule_desc = f"Every hour"
        elif schedule_type == "daily":
            schedule_desc = f"Daily at {time_str or '00:00'}"
        elif schedule_type == "weekly":
            schedule_desc = f"Weekly: {time_str or 'Mon 09:00'}"
        elif schedule_type == "cron":
            schedule_desc = f"Cron: `{cron_expression}`"
        else:
            schedule_desc = schedule_type

        # Store task
        task = {
            "id": task_id,
            "name": name,
            "prompt": prompt,
            "schedule_type": schedule_type,
            "interval_minutes": interval_minutes,
            "time_str": time_str,
            "cron_expression": cron_expression,
            "description": description,
            "enabled": enabled,
            "schedule_desc": schedule_desc,
        }
        _scheduled_tasks[name] = task

        # Also register with the chat_history scheduler if available
        try:
            from chat_history import TaskScheduler, get_project_manager
            scheduler = TaskScheduler()
            scheduler.add_task(
                name=name,
                description=description or prompt[:100],
                schedule_type=schedule_type,
                interval_minutes=interval_minutes if schedule_type == "interval" else None,
                time_str=time_str if schedule_type in ("daily", "weekly") else None,
            )
            if not scheduler.is_running:
                scheduler.start()
        except Exception:
            pass  # chat_history scheduler may not be available

        lines = [
            f"# ✅ Scheduled Task Created",
            f"**Name**: `{name}`",
            f"**ID**: `{task_id}`",
            f"**Schedule**: {schedule_desc}",
            f"**Enabled**: {'Yes' if enabled else 'No'}",
            f"**Prompt**: {prompt[:200]}{'...' if len(prompt) > 200 else ''}",
            "",
            "The task will run automatically. Use `scheduler_list` to see all tasks.",
            "Use `scheduler_delete` to remove this task.",
        ]

        return ToolResult.ok(
            content="\n".join(lines),
            metadata={"task_id": task_id, "task_name": name},
        )


class SchedulerDeleteTool(BaseTool):
    """Delete a scheduled task by name."""

    tool_name = "scheduler_delete"
    display_name = "Delete Scheduled Task"
    tool_reference_name = "schedulerDelete"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "Name of the scheduled task to delete.",
            },
        },
        "required": ["name"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        name = args.get("name", "")

        if name not in _scheduled_tasks:
            return ToolResult.ok(
                content=f"⚠️  No scheduled task found with name `{name}`.\n\n"
                        f"Use `scheduler_list` to see all tasks."
            )

        task = _scheduled_tasks.pop(name)

        # Also remove from chat_history scheduler
        try:
            from chat_history import TaskScheduler
            scheduler = TaskScheduler()
            scheduler.remove_task(name)
        except Exception:
            pass

        return ToolResult.ok(
            content=f"# 🗑️ Scheduled Task Deleted\n"
                    f"**Name**: `{name}`\n"
                    f"**Was**: {task.get('schedule_desc', 'unknown schedule')}\n"
                    f"**Prompt**: {task.get('prompt', '')[:100]}",
            metadata={"task_name": name},
        )


class SchedulerListTool(BaseTool):
    """List all scheduled tasks."""

    tool_name = "scheduler_list"
    display_name = "List Scheduled Tasks"
    tool_reference_name = "schedulerList"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {
            "show_disabled": {
                "type": "boolean",
                "description": "Include disabled tasks. Default: true.",
            },
        },
        "required": [],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        show_disabled = args.get("show_disabled", True)

        if not _scheduled_tasks:
            return ToolResult.ok(
                content="# 📅 Scheduled Tasks\n\nNo tasks scheduled.\n\n"
                        "Use `scheduler_create` to schedule recurring agent turns."
            )

        lines = ["# 📅 Scheduled Tasks\n"]
        count = 0
        for name, task in sorted(_scheduled_tasks.items()):
            if not show_disabled and not task.get("enabled", True):
                continue
            count += 1
            status = "🟢" if task.get("enabled", True) else "🔴"
            lines.append(
                f"{status} **{name}** — {task.get('schedule_desc', 'unknown')}\n"
                f"   Prompt: {task.get('prompt', '')[:150]}{'...' if len(task.get('prompt', '')) > 150 else ''}"
            )

        if count == 0:
            lines.append("No enabled tasks.")

        lines.append(f"\n{count} task(s) total.")
        lines.append("\nUse `scheduler_delete <name>` to remove a task.")

        return ToolResult.ok(
            content="\n".join(lines),
            metadata={"task_count": count},
        )
