# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/grok/subagent_message_tool.py — SendSubagentMessageTool

Port of grok-build xai-grok-tools send_subagent_message:
parent → child steering for active sub-agents. The platform steers
active turns through engine.steer() (the grok InterjectionBuffer).
"""

from __future__ import annotations

from typing import Any

from tools.copilot.tool_base import BaseTool, ToolContext, ToolResult


class SendSubagentMessageTool(BaseTool):
    """Steer an active sub-agent without cancelling it."""

    tool_name = "send_subagent_message"
    display_name = "Send Sub-Agent Message"
    tool_reference_name = "sendSubagentMessage"

    tool_schema = {
        "type": "object",
        "properties": {
            "agent_id": {"type": "string",
                         "description": "The sub-agent id to message."},
            "message": {"type": "string",
                        "description": "The steering message."},
        },
        "required": ["agent_id", "message"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        agent_id = str(args.get("agent_id", ""))
        message = str(args.get("message", ""))
        if not agent_id or not message:
            return ToolResult.fail("'agent_id' and 'message' are required")

        try:
            from agents.grok.ipp_executor import _ENGINES
            engine = _ENGINES.get(agent_id)
            if engine is None:
                # Fall back: try the copilot engine cache
                from agents.copilot.ipp_executor import _ENGINES as C_E
                engine = C_E.get(agent_id)
            if engine is None:
                return ToolResult.fail(
                    f"No active sub-agent '{agent_id}'",
                    error_type="not_found")
            steer = getattr(engine, "steer", None)
            if steer is None:
                return ToolResult.fail(
                    f"Agent '{agent_id}' does not support steering")
            steer(message)
            return ToolResult.ok(
                content=f"Message delivered to sub-agent '{agent_id}'.",
                metadata={"agent_id": agent_id, "delivered": True})
        except Exception as e:
            return ToolResult.fail(f"Failed to message '{agent_id}': {e}")
