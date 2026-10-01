# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/grok/use_tool.py — search_tool / use_tool (grok-build port)

Port of grok-build xai-tool-runtime/search.rs + the use_tool skill/MCP
invocation:

  search_tool — search available tools/skills/MCP by keyword
  use_tool    — invoke a tool by name (dynamic registry lookup —
                the model can call any registered tool through this
                generic gateway)
"""

from __future__ import annotations

from typing import Any

from tools.copilot.tool_base import BaseTool, ToolContext, ToolResult


def _registry():
    from tools.copilot.tool_registry import get_tool_registry
    return get_tool_registry()


def _score(name: str, query_l: str) -> int:
    lowered = name.lower()
    if lowered == query_l:
        return 3
    if query_l in lowered:
        return 2
    if any(token in lowered for token in query_l.split()):
        return 1
    return 0


class SearchToolTool(BaseTool):
    """Search the tool index (ToolSearchIndex port)."""

    tool_name = "search_tool"
    display_name = "Search Tool"
    tool_reference_name = "searchTool"
    deferred = True

    tool_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string",
                      "description": "Keyword describing what the tool "
                                     "should do."},
            "top_k": {"type": "integer", "minimum": 1, "maximum": 20,
                      "description": "Max results. Default 10."},
        },
        "required": ["query"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        query = str(args.get("query", "")).strip()
        if not query:
            return ToolResult.fail("'query' is required")
        reg = _registry()
        query_l = query.lower()
        scored = []
        for name in sorted(reg.list_names()):
            s = _score(name, query_l)
            if s:
                tool = reg.get(name)
                scored.append((s, name,
                               (tool.model_description or
                                getattr(tool, "user_description", ""))
                               [:120]))
        scored.sort(key=lambda item: (-item[0], item[1]))
        top = scored[:int(args.get("top_k", 10))]
        if not top:
            return ToolResult.ok(
                content=f"No tools match '{query}'.",
                metadata={"query": query, "count": 0})
        body = "\n".join(f"- {name}: {desc}" for _, name, desc in top)
        return ToolResult.ok(
            content=f"{len(top)} tool(s) matching '{query}':\n{body}",
            metadata={"query": query, "count": len(top),
                      "tools": [name for _, name, _ in top]})


class UseToolTool(BaseTool):
    """Invoke any registered tool by name (use_tool gateway)."""

    tool_name = "use_tool"
    display_name = "Use Tool"
    tool_reference_name = "useTool"

    tool_schema = {
        "type": "object",
        "properties": {
            "name": {"type": "string",
                     "description": "The registered tool name to invoke."},
            "arguments": {"type": "object",
                          "description": "Arguments for the tool."},
        },
        "required": ["name"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        name = str(args.get("name", "")).strip()
        if not name:
            return ToolResult.fail("'name' is required")
        reg = _registry()
        result = await reg.execute_tool(
            name, dict(args.get("arguments", {}) or {}), ctx)
        if result.has_error:
            return ToolResult.fail(
                f"use_tool → {name}: {result.error}",
                error_type=result.error_type or "tool_error",
                **result.metadata)
        return result
