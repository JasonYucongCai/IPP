# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/grok/memory_tools.py — Grok memory tools (grok-build port)

Port of grok-build xai-grok-memory tools:

  memory_search — keyword search over workspace + global MEMORY.md
                  files (top-k, scored)
  memory_get    — full read of a memory scope

Wired to agents/grok/memory_files.py (WorkspaceMemory — the
~/.grok/memory/{slug}-{hash8}/MEMORY.md store).
"""

from __future__ import annotations

import os
from typing import Any

from tools.copilot.tool_base import BaseTool, MemoryTool, ToolContext, ToolResult


def _workspace_memory(ctx: ToolContext):
    from agents.grok.memory_files import WorkspaceMemory
    return WorkspaceMemory(ctx.workspace_root or os.getcwd())


class MemorySearchTool(MemoryTool):
    """Keyword search across grok memory files (memory_search)."""

    tool_name = "memory_search"
    display_name = "Memory Search"
    tool_reference_name = "memorySearch"
    deferred = True

    tool_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string",
                      "description": "Keywords to search memory for."},
            "top_k": {"type": "integer", "minimum": 1, "maximum": 20,
                      "description": "Max results. Default 5."},
        },
        "required": ["query"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        query = str(args.get("query", "")).strip()
        if not query:
            return ToolResult.fail("'query' is required")
        memory = _workspace_memory(ctx)
        results = memory.search(query, top_k=int(args.get("top_k", 5)))
        if not results:
            return ToolResult.ok(
                content=f"No memory entries match '{query}'.",
                metadata={"query": query, "count": 0})
        body = "\n".join(
            f"[{r['scope']}] {r['line']}" for r in results)
        return ToolResult.ok(
            content=f"{len(results)} memory match(es) for '{query}':\n{body}",
            metadata={"query": query, "count": len(results),
                      "results": results})


class MemoryGetTool(MemoryTool):
    """Full read of a memory scope (memory_get)."""

    tool_name = "memory_get"
    display_name = "Memory Get"
    tool_reference_name = "memoryGet"

    tool_schema = {
        "type": "object",
        "properties": {
            "scope": {"type": "string",
                      "enum": ["workspace", "global"],
                      "description": "Which memory file to read. "
                                     "Default: workspace."},
        },
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        memory = _workspace_memory(ctx)
        scope = str(args.get("scope", "workspace"))
        content = memory.get(scope)
        if not content.strip():
            return ToolResult.ok(
                content=f"({scope} memory is empty)",
                metadata={"scope": scope})
        return ToolResult.ok(
            content=content,
            metadata={"scope": scope, "chars": len(content),
                      "path": str(memory.path if scope == "workspace"
                                  else memory.global_path)})
