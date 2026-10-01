# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""tools/grok/register.py — Register all Grok-specific tools (~8 tools)"""
from __future__ import annotations

import logging

logger = logging.getLogger("codex.tools.grok.register")

_REGISTERED = False


def register_all_grok_tools() -> int:
    """Register all Grok-specific tools into the global ToolRegistry.

    Returns the number of tools registered.

    These tools are Grok-specific and not found in Codex/Copilot:
      - enter_plan_mode / exit_plan_mode / get_plan_status
      - ask_user_question
      - update_goal / get_goal_status
      - scheduler_create / scheduler_delete / scheduler_list
    """
    global _REGISTERED
    if _REGISTERED:
        from tools.copilot.tool_registry import get_tool_registry
        return 0  # Already registered

    from tools.copilot.tool_registry import get_tool_registry
    reg = get_tool_registry()

    # ── Plan Tools ─────────────────────────────────────────────────
    from .plan_tools import EnterPlanModeTool, ExitPlanModeTool, GetPlanStatusTool
    reg.register_many([
        EnterPlanModeTool(),
        ExitPlanModeTool(),
        GetPlanStatusTool(),
    ])

    # ── Question Tools ─────────────────────────────────────────────
    from .question_tools import AskUserQuestionTool
    reg.register(AskUserQuestionTool())

    # ── Goal Tools ─────────────────────────────────────────────────
    from .goal_tools import UpdateGoalTool, GetGoalStatusTool
    reg.register_many([UpdateGoalTool(), GetGoalStatusTool()])

    # ── Scheduler Tools ────────────────────────────────────────────
    from .scheduler_tools import (
        SchedulerCreateTool, SchedulerDeleteTool, SchedulerListTool,
    )
    reg.register_many([
        SchedulerCreateTool(),
        SchedulerDeleteTool(),
        SchedulerListTool(),
    ])

    # ── Monitor Tools ──────────────────────────────────────────────
    from .monitor_tools import MonitorStartTool, MonitorCheckTool, MonitorStopTool
    reg.register_many([
        MonitorStartTool(),
        MonitorCheckTool(),
        MonitorStopTool(),
    ])

    # ── Media Tools ────────────────────────────────────────────────
    from .media_tools import ImageGenTool, ImageEditTool, DeployAppTool, VideoGenTool
    reg.register_many([
        ImageGenTool(),
        ImageEditTool(),
        DeployAppTool(),
        VideoGenTool(),
    ])

    # ── Web Fetch Tool ────────────────────────────────────────────
    from .web_fetch_tool import WebFetchTool
    reg.register(WebFetchTool())

    # ── LSP Tool ─────────────────────────────────────────────────
    from .lsp_tool import LspTool
    reg.register(LspTool())

    # ── grok-build architecture tools ─────────────────────────────
    from .memory_tools import MemorySearchTool, MemoryGetTool
    reg.register_many([MemorySearchTool(), MemoryGetTool()])

    from .subagent_message_tool import SendSubagentMessageTool
    reg.register(SendSubagentMessageTool())

    from .workflow_tool import WorkflowTool
    reg.register(WorkflowTool())

    from .use_tool import SearchToolTool, UseToolTool
    reg.register_many([SearchToolTool(), UseToolTool()])

    total = 23
    _REGISTERED = True
    logger.info(f"Grok: {total} tools registered (plan, question, goal, "
                f"scheduler, monitor, media, web_fetch, lsp, memory, "
                f"subagent-message, workflow, search/use)")
    return total
