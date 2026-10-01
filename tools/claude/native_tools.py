# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/claude/native_tools.py — Claude Code CLI native tool names

The REAL Claude Code CLI exposes tools under these names (models
trained on Claude Code call them directly):

  TodoWrite      → task list management            (→ manage_todo_list)
  Task           → spawn a sub-agent               (→ spawn_agent)
  BashOutput     → poll background shell output    (→ get_task_output)
  KillShell      → kill a background shell         (→ kill_terminal)
  KillTask       → cancel a sub-agent              (→ cancel_agent)
  AgentOutput    → wait for a sub-agent's result   (→ wait_agent)
  AskUserQuestion→ structured questions            (→ ask_user_question)
  NotebookEdit   → edit a notebook                 (→ edit_notebook)
  WebFetch       → fetch a URL                     (→ web_fetch)
  WebSearch      → web search                      (→ web_search)

Each delegates to the platform implementation through the tool
registry's lifecycle (resolve → validate → prepare → invoke), so the
guardrail envelope is never bypassed.
"""

from __future__ import annotations

import logging
from typing import Any

from tools.copilot.tool_base import BaseTool, ToolContext, ToolResult

logger = logging.getLogger("codex.tools.claude.native")


class _DelegatingTool(BaseTool):
    """A Claude-named tool that delegates to a platform tool.

    Subclasses set: claude_tool_name (display) and delegate_to
    (the platform tool name).
    """

    delegate_to: str = ""

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        from tools.copilot.tool_registry import get_tool_registry
        reg = get_tool_registry()
        result = await reg.execute_tool(self.delegate_to, args, ctx)
        # Rebrand errors with the Claude tool name so the model can
        # self-correct against the name it actually called.
        if result.has_error:
            return ToolResult.fail(
                f"{self.tool_name} → {self.delegate_to}: "
                f"{result.error}",
                error_type=result.error_type or "tool_error",
                **result.metadata)
        return result


class TodoWriteTool(BaseTool):
    """Claude Code's TodoWrite — full todo-list replacement.

    Claude Code schema: {todos: [{content, status: pending|
    in_progress|completed, activeForm}]}. Translated to the registry's
    manage_todo_list todo_list format.
    """

    tool_name = "TodoWrite"
    display_name = "Todo Write"
    tool_reference_name = "TodoWrite"

    tool_schema = {
        "type": "object",
        "properties": {
            "todos": {
                "type": "array",
                "description": "The COMPLETE todo list (replaces the "
                               "previous list).",
                "items": {
                    "type": "object",
                    "required": ["content", "status"],
                    "properties": {
                        "content": {"type": "string",
                                    "description": "The todo text."},
                        "status": {"type": "string",
                                   "enum": ["pending", "in_progress",
                                           "completed"]},
                        "activeForm": {"type": "string",
                                       "description": "Present-tense "
                                                      "form."},
                    },
                },
            },
        },
        "required": ["todos"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        todos = args.get("todos") or []
        if not todos:
            return ToolResult.ok(content="Todo list is now empty.")
        todo_list = []
        status_map = {"pending": "not-started", "in_progress": "in-progress",
                      "completed": "completed"}
        for i, todo in enumerate(todos, 1):
            if not isinstance(todo, dict):
                continue
            todo_list.append({
                "id": i,
                "title": str(todo.get("content", todo.get("title", ""))),
                "status": status_map.get(
                    str(todo.get("status", "pending")), "not-started"),
            })
        from tools.copilot.tool_registry import get_tool_registry
        reg = get_tool_registry()
        result = await reg.execute_tool(
            "manage_todo_list", {"todo_list": todo_list}, ctx)
        if result.has_error:
            return ToolResult.fail(
                f"TodoWrite → manage_todo_list: {result.error}",
                error_type=result.error_type or "tool_error",
                **result.metadata)
        return ToolResult.ok(
            content=f"TodoWrite ({len(todo_list)} items):\n{result.content}",
            metadata={"items": len(todo_list)})


class TaskTool(_DelegatingTool):
    tool_name = "Task"
    display_name = "Task (Sub-Agent)"
    delegate_to = "spawn_agent"

    tool_schema = {
        "type": "object",
        "properties": {
            "name": {"type": "string",
                     "description": "Name for the sub-agent."},
            "task": {"type": "string",
                     "description": "The task prompt for the sub-agent."},
            "context": {"type": "string",
                        "description": "Optional parent context."},
        },
        "required": ["name", "task"],
    }


class BashOutputTool(_DelegatingTool):
    tool_name = "BashOutput"
    display_name = "Bash Output"
    delegate_to = "get_task_output"

    tool_schema = {
        "type": "object",
        "properties": {
            "id": {"type": "string",
                   "description": "The background task id."},
        },
        "required": ["id"],
    }


class KillShellTool(_DelegatingTool):
    tool_name = "KillShell"
    display_name = "Kill Shell"
    delegate_to = "kill_terminal"

    tool_schema = {
        "type": "object",
        "properties": {
            "id": {"type": "string",
                   "description": "The terminal/task id to kill."},
        },
        "required": ["id"],
    }


class KillTaskTool(_DelegatingTool):
    tool_name = "KillTask"
    display_name = "Kill Task"
    delegate_to = "cancel_agent"

    tool_schema = {
        "type": "object",
        "properties": {
            "agent_id": {"type": "string",
                         "description": "The sub-agent id to cancel."},
        },
        "required": ["agent_id"],
    }


class AgentOutputTool(_DelegatingTool):
    tool_name = "AgentOutput"
    display_name = "Agent Output"
    delegate_to = "wait_agent"

    tool_schema = {
        "type": "object",
        "properties": {
            "agent_id": {"type": "string",
                         "description": "The sub-agent id to wait for."},
            "timeout_seconds": {"type": "integer",
                                "description": "Max wait seconds."},
        },
        "required": ["agent_id"],
    }


class AskUserQuestionTool(_DelegatingTool):
    tool_name = "AskUserQuestion"
    display_name = "Ask User Question"
    delegate_to = "ask_user_question"

    tool_schema = {
        "type": "object",
        "properties": {
            "questions": {"type": "array", "items": {"type": "object"}},
        },
        "required": ["questions"],
    }


class NotebookEditTool(_DelegatingTool):
    tool_name = "NotebookEdit"
    display_name = "Notebook Edit"
    delegate_to = "edit_notebook"

    tool_schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string",
                     "description": "Notebook file path."},
            "cell_id": {"type": "string"},
            "new_content": {"type": "string"},
        },
        "required": ["path"],
    }


class WebFetchTool(_DelegatingTool):
    tool_name = "WebFetch"
    display_name = "Web Fetch"
    delegate_to = "web_fetch"
    runs_in_workspace = False

    tool_schema = {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "URL to fetch."},
            "query": {"type": "string",
                      "description": "Optional content query."},
        },
        "required": ["url"],
    }


class WebSearchTool(_DelegatingTool):
    tool_name = "WebSearch"
    display_name = "Web Search"
    delegate_to = "web_search"
    runs_in_workspace = False

    tool_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string",
                      "description": "Search query."},
        },
        "required": ["query"],
    }


CLAUDE_NATIVE_TOOL_CLASSES = [
    TodoWriteTool, TaskTool, BashOutputTool, KillShellTool, KillTaskTool,
    AgentOutputTool, AskUserQuestionTool, NotebookEditTool, WebFetchTool,
    WebSearchTool,
]
