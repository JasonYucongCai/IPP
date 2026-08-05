# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/tool_bridge.py — ToolBridge Pattern (Grok-style)

Ported from Rust: xai-grok-tools/src/bridge.rs

The ToolBridge is the session-layer dispatch between the agent and tools.
It wraps the ToolRegistry and provides:
  - Tool discovery (which tools for this agent + model)
  - Tool dispatch (call a tool by name with context)
  - Tool definition generation (OpenAI-compatible JSON schemas)
  - MCP tool integration
  - Token budget tracking per tool call
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

from tools.copilot.tool_base import ToolContext, ToolResult

logger = logging.getLogger("codex.grok.tool_bridge")


# ══════════════════════════════════════════════════════════════════════════════
# ToolBridge
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ToolCallRecord:
    """Record of a single tool execution for telemetry/debugging."""
    tool_name: str
    args: dict
    result: str = ""
    tool_call_id: str = ""
    duration_ms: float = 0.0
    success: bool = True
    error: Optional[str] = None
    timestamp: float = field(default_factory=time.time)
    tokens_consumed: int = 0


@dataclass
class BridgeConfig:
    """Configuration for the ToolBridge."""
    max_output_chars: int = 20000       # Max chars per tool output (Grok default)
    max_output_bytes: int = 40000       # Max bytes per tool output
    truncation_message: str = "...[output truncated]"
    track_telemetry: bool = True
    validate_args: bool = True
    timeout_seconds: float = 120.0      # Max time for a tool call


class ToolBridge:
    """Bridges the agent loop to the tool registry.

    Ported from: Rust xai-grok-tools ToolBridge.

    Usage:
        bridge = ToolBridge(tool_registry, allowed_tools={"read_file", "write_file", ...})
        defs = bridge.get_tool_definitions()  # For sending to LLM
        result = await bridge.call("read_file", {"path": "src/main.py"}, ctx)
    """

    def __init__(
        self,
        tool_registry: Any = None,
        allowed_tools: Optional[set[str]] = None,
        disallowed_tools: Optional[set[str]] = None,
        mcp_tools: Optional[list[dict]] = None,
        config: Optional[BridgeConfig] = None,
    ):
        self._tool_registry = tool_registry
        self.allowed_tools = allowed_tools or set()
        self.disallowed_tools = disallowed_tools or set()
        self._mcp_tools = mcp_tools or []
        self.config = config or BridgeConfig()
        self._call_history: list[ToolCallRecord] = []
        self._total_tokens_consumed: int = 0

    # ── Tool definitions ─────────────────────────────────────────────

    def get_tool_definitions(self, model_id: str = "") -> list[dict]:
        """Get OpenAI-compatible tool definitions.

        Filters by allowed/disallowed and includes MCP tools.
        """
        if not self._tool_registry:
            return []

        all_defs = self._tool_registry.get_all_definitions(model_id or "")

        # Filter by allowed/disallowed
        if self.allowed_tools:
            all_defs = [d for d in all_defs
                       if d.get("function", {}).get("name", "") in self.allowed_tools]

        if self.disallowed_tools:
            all_defs = [d for d in all_defs
                       if d.get("function", {}).get("name", "") not in self.disallowed_tools]

        # Add MCP tools
        for mcp_tool in self._mcp_tools:
            all_defs.append({
                "type": "function",
                "function": {
                    "name": mcp_tool.get("name", "unknown"),
                    "description": mcp_tool.get("description", ""),
                    "parameters": mcp_tool.get("parameters", {"type": "object", "properties": {}}),
                },
            })

        return all_defs

    def get_tool_count(self) -> int:
        """Number of active tools."""
        defs = self.get_tool_definitions()
        return len(defs)

    def has_tool(self, name: str) -> bool:
        """Check if a tool is available."""
        if name in self.disallowed_tools:
            return False
        if self.allowed_tools and name not in self.allowed_tools:
            return False
        if self._tool_registry:
            return self._tool_registry.get(name) is not None
        return any(t.get("name") == name for t in self._mcp_tools)

    # ── Tool execution ───────────────────────────────────────────────

    async def call(
        self,
        tool_name: str,
        args: dict,
        ctx: ToolContext,
        model_id: str = "",
    ) -> str:
        """Execute a tool and return its result as a string.

        Args:
            tool_name: The tool's registered name.
            args: Tool arguments (already parsed from JSON).
            ctx: ToolContext with session state.
            model_id: Model ID for model-specific tool variants.

        Returns:
            Tool result as a string (truncated if needed).
        """
        start_time = time.time()
        record = ToolCallRecord(tool_name=tool_name, args=args,
                               tool_call_id=ctx.request_id)

        try:
            # ── Check if tool is available ──────────────────────────
            if tool_name in self.disallowed_tools:
                raise ValueError(f"Tool '{tool_name}' is disallowed")

            if self.allowed_tools and tool_name not in self.allowed_tools:
                raise ValueError(f"Tool '{tool_name}' is not in allowed set")

            # ── Execute — via the tools.mcp IPP executor (guardrail) ─
            if self._tool_registry:
                from ipp.api import execute as _ipp_execute
                _r = _ipp_execute("tools.mcp", {"operation": "execute", "data": {
                    "tool_name": tool_name, "arguments": args, "model_id": model_id,
                    "workspace_root": getattr(ctx, "workspace_root", ""),
                    "session_id": getattr(ctx, "session_id", ""),
                    "request_id": getattr(ctx, "request_id", ""),
                    "agent_name": getattr(ctx, "agent_name", "ipp"),
                }})
                result_str = str(_r.output.get("result", ""))
            else:
                # Fallback: check MCP tools
                result_str = f"[Tool '{tool_name}' executed but no registry available]"

            # ── Truncate if needed ──────────────────────────────────
            if len(result_str) > self.config.max_output_chars:
                result_str = (result_str[:self.config.max_output_chars]
                             + self.config.truncation_message)

            record.result = result_str
            record.duration_ms = (time.time() - start_time) * 1000
            record.success = True

            if self.config.track_telemetry:
                self._call_history.append(record)

            return result_str

        except Exception as e:
            record.duration_ms = (time.time() - start_time) * 1000
            record.success = False
            record.error = str(e)
            if self.config.track_telemetry:
                self._call_history.append(record)

            error_msg = f"[ERROR] Tool '{tool_name}' failed: {str(e)}"
            logger.error(error_msg)
            return error_msg

    # ── MCP support ──────────────────────────────────────────────────

    def add_mcp_tool(self, tool_def: dict) -> None:
        """Add an MCP-discovered tool."""
        self._mcp_tools.append(tool_def)

    def remove_mcp_tools(self, server_name: str) -> int:
        """Remove all MCP tools from a specific server. Returns count removed."""
        before = len(self._mcp_tools)
        self._mcp_tools = [t for t in self._mcp_tools
                          if not t.get("name", "").startswith(f"mcp__{server_name}__")]
        return before - len(self._mcp_tools)

    # ── Telemetry ────────────────────────────────────────────────────

    def get_call_history(self, limit: int = 50) -> list[dict]:
        """Get recent tool call history."""
        records = self._call_history[-limit:]
        return [
            {
                "tool": r.tool_name,
                "args_summary": str(r.args)[:100],
                "duration_ms": round(r.duration_ms, 1),
                "success": r.success,
                "error": r.error,
            }
            for r in records
        ]

    def get_stats(self) -> dict:
        """Get tool usage statistics."""
        tool_counts = {}
        for r in self._call_history:
            tool_counts[r.tool_name] = tool_counts.get(r.tool_name, 0) + 1

        success_rate = 0
        if self._call_history:
            success_rate = sum(1 for r in self._call_history if r.success) / len(self._call_history)

        return {
            "total_calls": len(self._call_history),
            "success_rate": round(success_rate, 3),
            "tools_used": tool_counts,
            "most_used": max(tool_counts.items(), key=lambda x: x[1])
            if tool_counts else None,
            "active_tools": self.get_tool_count(),
        }

    def reset(self) -> None:
        """Clear call history."""
        self._call_history.clear()
        self._total_tokens_consumed = 0


# ── Factory function ──────────────────────────────────────────────────

def create_tool_bridge(
    allowed_tools: Optional[set[str]] = None,
    disallowed_tools: Optional[set[str]] = None,
) -> ToolBridge:
    """Create a ToolBridge from the global ToolRegistry.

    Args:
        allowed_tools: Set of allowed tool names (from toolset preset).
        disallowed_tools: Set of explicitly disallowed tools.

    Returns:
        Configured ToolBridge.
    """
    from tools.ipp_executor import get_tool_registry
    return ToolBridge(
        tool_registry=get_tool_registry(),
        allowed_tools=allowed_tools,
        disallowed_tools=disallowed_tools,
    )
