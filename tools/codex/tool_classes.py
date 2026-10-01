# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/codex/tool_classes.py — Codex tools as proper BaseTool subclasses

Wraps each of the 19 flat Codex tool functions as BaseTool classes,
so they can be registered in the same ToolRegistry as Copilot tools.

All 19 tools + the original flat functions remain available for backward compat.
"""

from __future__ import annotations

import asyncio
import os
import json
import time
import uuid
from typing import Any

from tools.copilot.tool_base import (
    BaseTool, ReadOnlyTool, EditTool, ExecuteTool, WebTool,
    ToolContext, ToolResult, PreparedInvocation,
)
from tools.codex.tools import (
    TOOLS, TOOL_MAP, execute_tool,
    tool_shell_command, tool_read_file, tool_write_file,
    tool_list_directory, tool_search_files, tool_grep_search,
    tool_apply_patch, tool_view_image, tool_current_time,
    tool_plan, tool_request_user_input,
    tool_spawn_agent, tool_wait_agent, tool_list_agents, tool_cancel_agent,
    tool_send_notification, tool_memory_read, tool_memory_write,
    tool_web_search, tool_web_fetch, tool_interrupt,
    tool_enter_plan_mode, tool_exit_plan_mode, tool_get_plan_status,
)


# ── Helper: look up the original JSON Schema from TOOLS ──────────────

def _schema_for(name: str) -> dict:
    for t in TOOLS:
        if t.get("function", {}).get("name") == name:
            s = dict(t["function"]["parameters"])
            s.setdefault("type", "object")
            s.setdefault("properties", {})
            s.setdefault("required", [])
            return s
    return {"type": "object", "properties": {}, "required": []}


# ── Read Tools ───────────────────────────────────────────────────────

class CodexReadFileTool(ReadOnlyTool):
    tool_name = "read_file"
    display_name = "Read File"
    tool_reference_name = "readFile"
    tool_schema = _schema_for("read_file")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        try:
            result = tool_read_file(
                args.get("path", ""),
                args.get("start_line"), args.get("end_line"),
            )
            return ToolResult.ok(content=result)
        except Exception as e:
            return ToolResult.fail(str(e))


class CodexListDirectoryTool(ReadOnlyTool):
    tool_name = "list_directory"
    display_name = "List Directory"
    tool_reference_name = "listDir"
    tool_schema = _schema_for("list_directory")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_list_directory(
            args.get("path", ""), args.get("show_hidden", False)))


class CodexSearchFilesTool(ReadOnlyTool):
    tool_name = "search_files"
    display_name = "Search Files (Glob)"
    tool_reference_name = "fileSearch"
    tool_schema = _schema_for("search_files")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_search_files(args.get("pattern", "")))


class CodexGrepSearchTool(ReadOnlyTool):
    tool_name = "grep_search"
    display_name = "Text Search (Grep)"
    tool_reference_name = "textSearch"
    tool_schema = _schema_for("grep_search")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_grep_search(
            args.get("query", ""), args.get("include_pattern", ""),
            args.get("context_lines", 0), args.get("max_matches", 30)))


class CodexViewImageTool(ReadOnlyTool):
    tool_name = "view_image"
    display_name = "View Image"
    tool_reference_name = "viewImage"
    tool_schema = _schema_for("view_image")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_view_image(args.get("path", "")))


class CodexCurrentTimeTool(ReadOnlyTool):
    tool_name = "current_time"
    display_name = "Current Time"
    tool_schema = _schema_for("current_time")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_current_time())


class CodexMemoryReadTool(ReadOnlyTool):
    tool_name = "memory_read"
    display_name = "Memory Read"
    tool_reference_name = "memoryRead"
    tags = ["memory"]
    tool_schema = _schema_for("memory_read")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_memory_read(
            args.get("key", "*"), args.get("default_value", "")))


class CodexListAgentsTool(ReadOnlyTool):
    tool_name = "list_agents"
    display_name = "List Agents"
    tool_reference_name = "listAgents"
    tool_schema = _schema_for("list_agents")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_list_agents())


# ── Edit Tools ───────────────────────────────────────────────────────

class CodexWriteFileTool(EditTool):
    tool_name = "write_file"
    display_name = "Write File"
    tool_reference_name = "createFile"
    tool_schema = _schema_for("write_file")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_write_file(
            args.get("path", ""), args.get("content", "")))


class CodexApplyPatchTool(EditTool):
    tool_name = "apply_patch"
    display_name = "Apply Patch"
    tool_reference_name = "applyPatch"
    tool_schema = _schema_for("apply_patch")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_apply_patch(
            args.get("target_file", ""), args.get("patch_content", ""),
            args.get("description", "")))


class CodexMemoryWriteTool(EditTool):
    tool_name = "memory_write"
    display_name = "Memory Write"
    tool_reference_name = "memoryWrite"
    tags = ["memory"]
    tool_schema = _schema_for("memory_write")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_memory_write(
            args.get("key", ""), args.get("value", ""),
            args.get("ttl_seconds", 0), args.get("tags")))


# ── Execute Tools ────────────────────────────────────────────────────

class CodexShellCommandTool(ExecuteTool):
    tool_name = "shell_command"
    display_name = "Shell Command"
    tool_reference_name = "runInTerminal"
    tool_schema = _schema_for("shell_command")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_shell_command(
            args.get("command", ""), args.get("cwd", ""), args.get("env")))


# ── Plan Tools ───────────────────────────────────────────────────────

class CodexPlanTool(ReadOnlyTool):
    tool_name = "plan"
    display_name = "Create Plan"
    tool_schema = _schema_for("plan")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_plan(
            args.get("title", ""), args.get("steps", [])))


class CodexRequestUserInputTool(ReadOnlyTool):
    tool_name = "request_user_input"
    display_name = "Request User Input"
    tool_reference_name = "askUser"
    tool_schema = _schema_for("request_user_input")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_request_user_input(
            args.get("question", ""), args.get("choices"),
            args.get("default", "")))


# ── Sub-Agent Tools ──────────────────────────────────────────────────

class CodexSpawnAgentTool(BaseTool):
    tool_name = "spawn_agent"
    display_name = "Spawn Background Agent"
    tool_reference_name = "spawnAgent"
    deferred = True
    tags = ["sub-agent"]
    tool_schema = _schema_for("spawn_agent")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_spawn_agent(
            args.get("name", ""), args.get("task", ""), args.get("context", "")))


class CodexWaitAgentTool(BaseTool):
    tool_name = "wait_agent"
    display_name = "Wait for Agent"
    tool_reference_name = "waitAgent"
    deferred = True
    tags = ["sub-agent"]
    tool_schema = _schema_for("wait_agent")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_wait_agent(
            args.get("agent_id", ""), args.get("timeout_seconds", 120)))


class CodexCancelAgentTool(BaseTool):
    tool_name = "cancel_agent"
    display_name = "Cancel Agent"
    tool_reference_name = "cancelAgent"
    deferred = True
    tags = ["sub-agent"]
    tool_schema = _schema_for("cancel_agent")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_cancel_agent(args.get("agent_id", "")))


# ── Utility Tools ────────────────────────────────────────────────────

class CodexWebSearchTool(WebTool):
    tool_name = "web_search"
    display_name = "Web Search / Fetch"
    tool_reference_name = "fetchWebpage"
    deferred = True
    tool_schema = _schema_for("web_search")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_web_search(
            args.get("query", ""), args.get("max_results", 3),
            args.get("search_mode", "auto")))


class CodexSendNotificationTool(BaseTool):
    tool_name = "send_notification"
    display_name = "Send Notification"
    tool_reference_name = "sendNotification"
    deferred = True
    tags = ["utility"]
    tool_schema = _schema_for("send_notification")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_send_notification(
            args.get("title", ""), args.get("message", ""),
            args.get("priority", 0), args.get("url", ""), args.get("sound", "")))


# ── Extended Codex tools (codex-rs: web fetch, interrupt, plan mode) ──

class CodexWebFetchTool(WebTool):
    tool_name = "web_fetch"
    display_name = "Web Fetch"
    tool_reference_name = "webFetch"
    deferred = True
    runs_in_workspace = False
    tool_schema = _schema_for("web_fetch")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_web_fetch(
            args.get("url", ""), args.get("query", "")))


class CodexInterruptTool(BaseTool):
    tool_name = "interrupt"
    display_name = "Interrupt"
    tool_reference_name = "interrupt"
    tags = ["utility"]
    tool_schema = _schema_for("interrupt")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_interrupt(
            args.get("reason", "")))


class CodexEnterPlanModeTool(ReadOnlyTool):
    tool_name = "enter_plan_mode"
    display_name = "Enter Plan Mode"
    tool_reference_name = "enterPlanMode"
    tags = ["plan"]
    tool_schema = _schema_for("enter_plan_mode")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_enter_plan_mode(
            args.get("title", "Plan")))


class CodexExitPlanModeTool(ReadOnlyTool):
    tool_name = "exit_plan_mode"
    display_name = "Exit Plan Mode"
    tool_reference_name = "exitPlanMode"
    tags = ["plan"]
    tool_schema = _schema_for("exit_plan_mode")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_exit_plan_mode())


class CodexGetPlanStatusTool(ReadOnlyTool):
    tool_name = "get_plan_status"
    display_name = "Get Plan Status"
    tool_reference_name = "getPlanStatus"
    tags = ["plan"]
    tool_schema = _schema_for("get_plan_status")

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=tool_get_plan_status())


# ── All Codex tool classes (24) ──────────────────────────────────────

CODEX_TOOL_CLASSES = [
    CodexReadFileTool, CodexListDirectoryTool, CodexSearchFilesTool,
    CodexGrepSearchTool, CodexViewImageTool, CodexCurrentTimeTool,
    CodexMemoryReadTool, CodexListAgentsTool,
    CodexWriteFileTool, CodexApplyPatchTool, CodexMemoryWriteTool,
    CodexShellCommandTool,
    CodexPlanTool, CodexRequestUserInputTool,
    CodexSpawnAgentTool, CodexWaitAgentTool, CodexCancelAgentTool,
    CodexWebSearchTool, CodexSendNotificationTool,
    CodexWebFetchTool, CodexInterruptTool,
    CodexEnterPlanModeTool, CodexExitPlanModeTool,
    CodexGetPlanStatusTool,
]
