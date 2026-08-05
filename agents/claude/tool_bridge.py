# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/claude/tool_bridge.py — Claude Code Tool Bridge

Ported from: Anthropic Claude Code CLI tool dispatch (TypeScript → Python)

The ClaudeToolBridge connects the agent loop to the tool registry:
  - Tool discovery (filtered by agent's toolset)
  - Tool dispatch with error handling
  - MCP tool integration
  - Telemetry tracking
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger("codex.claude.tool_bridge")


# ══════════════════════════════════════════════════════════════════════════════
# Data Types
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ToolCallRecord:
    """Record of a single tool execution."""
    tool_name: str
    args: dict
    result: str = ""
    tool_call_id: str = ""
    duration_ms: float = 0.0
    success: bool = True
    error: Optional[str] = None
    timestamp: float = field(default_factory=time.time)


@dataclass
class BridgeConfig:
    """Configuration for the tool bridge."""
    max_output_chars: int = 20_000
    max_output_bytes: int = 40_000
    truncation_message: str = "...[output truncated]"
    track_telemetry: bool = True
    validate_args: bool = True
    timeout_seconds: float = 120.0


# ══════════════════════════════════════════════════════════════════════════════
# ClaudeToolBridge
# ══════════════════════════════════════════════════════════════════════════════

class ClaudeToolBridge:
    """Bridges Claude's agent loop to the tool registry.

    Usage:
        bridge = ClaudeToolBridge(tool_registry, allowed_tools={"read_file", "write_file"})
        defs = bridge.get_tool_definitions()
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

    # ── Tool definitions ─────────────────────────────────────────────

    def get_tool_definitions(self, model_id: str = "") -> list[dict]:
        """Get OpenAI-compatible tool definitions filtered by allowed/disallowed."""
        if not self._tool_registry:
            return []

        all_defs = self._tool_registry.get_all_definitions(model_id or "")

        # Filter by allowed
        if self.allowed_tools:
            all_defs = [
                d for d in all_defs
                if d.get("function", {}).get("name", "") in self.allowed_tools
            ]

        # Filter by disallowed
        if self.disallowed_tools:
            all_defs = [
                d for d in all_defs
                if d.get("function", {}).get("name", "") not in self.disallowed_tools
            ]

        # Add MCP tools
        for mcp_tool in self._mcp_tools:
            all_defs.append({
                "type": "function",
                "function": {
                    "name": mcp_tool.get("name", "unknown"),
                    "description": mcp_tool.get("description", ""),
                    "parameters": mcp_tool.get("parameters",
                        {"type": "object", "properties": {}}),
                },
            })

        return all_defs

    def get_tool_count(self) -> int:
        """Number of active tools."""
        return len(self.get_tool_definitions())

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
        ctx: Any,
        model_id: str = "",
    ) -> str:
        """Execute a tool and return its result.

        Args:
            tool_name: The tool's registered name.
            args: Tool arguments.
            ctx: ToolContext with session state.
            model_id: Model ID for model-specific variants.

        Returns:
            Tool result as a string (truncated if needed).
        """
        start_time = time.time()
        record = ToolCallRecord(
            tool_name=tool_name,
            args=args,
            tool_call_id=getattr(ctx, "request_id", ""),
        )

        try:
            # ── Check availability ──────────────────────────────────
            if tool_name in self.disallowed_tools:
                raise ValueError(f"Tool '{tool_name}' is disallowed")
            if self.allowed_tools and tool_name not in self.allowed_tools:
                raise ValueError(f"Tool '{tool_name}' not in allowed set")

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
                result_str = f"[No tool registry available for '{tool_name}']"

            # ── Truncate ───────────────────────────────────────────
            if len(result_str) > self.config.max_output_chars:
                result_str = (
                    result_str[:self.config.max_output_chars]
                    + self.config.truncation_message
                )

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

    def call_sync(self, tool_name: str, args: dict, ctx: Any, model_id: str = "") -> str:
        """Synchronous wrapper for tool calls."""
        return asyncio.run(self.call(tool_name, args, ctx, model_id))

    # ── Telemetry ────────────────────────────────────────────────────

    def get_call_history(self) -> list[ToolCallRecord]:
        """Get all tool call records."""
        return list(self._call_history)

    def get_stats(self) -> dict:
        """Get tool execution statistics."""
        total = len(self._call_history)
        successful = sum(1 for r in self._call_history if r.success)
        failed = total - successful
        total_duration = sum(r.duration_ms for r in self._call_history)

        # Tool frequency
        tool_freq: dict[str, int] = {}
        for r in self._call_history:
            tool_freq[r.tool_name] = tool_freq.get(r.tool_name, 0) + 1

        return {
            "total_calls": total,
            "successful": successful,
            "failed": failed,
            "total_duration_ms": total_duration,
            "tool_frequency": dict(sorted(tool_freq.items(),
                                         key=lambda x: x[1], reverse=True)[:10]),
        }

    def clear_history(self) -> None:
        """Clear call history."""
        self._call_history.clear()

    # ── Management ────────────────────────────────────────────────────

    def add_mcp_tools(self, tools: list[dict]) -> None:
        """Add MCP-provided tools."""
        self._mcp_tools.extend(tools)

    def set_allowed_tools(self, tools: set[str]) -> None:
        """Set the allowed tool set."""
        self.allowed_tools = tools

    def reset(self) -> None:
        """Reset bridge state."""
        self._call_history.clear()
        self._mcp_tools.clear()


# ══════════════════════════════════════════════════════════════════════════════
# Factory
# ══════════════════════════════════════════════════════════════════════════════

def create_claude_tool_bridge(
    allowed_tools: Optional[set[str]] = None,
    disallowed_tools: Optional[set[str]] = None,
    mcp_tools: Optional[list[dict]] = None,
) -> ClaudeToolBridge:
    """Create a ClaudeToolBridge with the unified tool registry."""
    from tools.ipp_executor import get_tool_registry
    registry = get_tool_registry()
    return ClaudeToolBridge(
        tool_registry=registry,
        allowed_tools=allowed_tools,
        disallowed_tools=disallowed_tools,
        mcp_tools=mcp_tools,
    )
