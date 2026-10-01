# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/copilot/run_subagent.py — RunSubagentTool + VS Code confirmations

Port of vscode-main built-in tools:

  runSubagent                             → run_subagent (agent + prompt +
                                            depth; runs an isolated turn via
                                            the agents registry)
  vscode_get_modified_files_confirmation  → vscode_get_modified_files_confirmation
                                            (lists modified files w/ diffs and
                                            requires approval)
  vscode_resolveDebugEventDetails_internal → vscode_resolveDebugEventDetails_internal
                                            (resolves a chat debug event id)
"""

from __future__ import annotations

import logging
import os
import uuid
from pathlib import Path
from typing import Any, Optional

from tools.copilot.tool_base import BaseTool, ToolContext, ToolResult

logger = logging.getLogger("codex.tools.run_subagent")

MAX_SUBAGENT_DEPTH = 3


class RunSubagentTool(BaseTool):
    """Launch a sub-agent for complex multi-step tasks (vscode-main
    runSubagentTool port).

    The sub-agent's final output is returned to the parent — the
    parent never sees intermediate reasoning.
    """

    tool_name = "run_subagent"
    display_name = "Run Sub-Agent"
    tool_reference_name = "runSubagent"

    tool_schema = {
        "type": "object",
        "properties": {
            "agent": {"type": "string",
                      "description": "The sub-agent name to launch."},
            "prompt": {"type": "string",
                       "description": "The task for the sub-agent."},
            "depth": {"type": "integer", "minimum": 1, "maximum": 5,
                      "description": "Nesting depth. Default 1."},
        },
        "required": ["agent", "prompt"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        agent_name = str(args.get("agent", "")).strip()
        prompt = str(args.get("prompt", "")).strip()
        depth = int(args.get("depth", 1) or 1)
        if not agent_name or not prompt:
            return ToolResult.fail("'agent' and 'prompt' are required")
        if depth > MAX_SUBAGENT_DEPTH:
            return ToolResult.fail(
                f"Sub-agent depth {depth} exceeds the maximum of "
                f"{MAX_SUBAGENT_DEPTH}")

        try:
            import asyncio
            from agents import create_engine
            sub = create_engine(engine_id="copilot",
                                session_id=f"subagent-{uuid.uuid4().hex[:8]}")
            # The engine's chat loop uses asyncio.run internally — run
            # the sub-agent turn on a worker thread so its event loop
            # never nests inside this tool's.
            output = await asyncio.to_thread(sub.run_task, prompt)
        except Exception as e:
            logger.exception("sub-agent %s crashed", agent_name)
            return ToolResult.fail(f"Sub-agent '{agent_name}' failed: {e}")

        return ToolResult.ok(
            content=f"Subagent output ({agent_name}):\n{output}",
            metadata={"agent": agent_name, "depth": depth, "ok": True})


class GetModifiedFilesConfirmationTool(BaseTool):
    """The modified-files confirmation UI (vscode-main confirmationTool)."""

    tool_name = "vscode_get_modified_files_confirmation"
    display_name = "Modified Files Confirmation"
    tool_reference_name = "getModifiedFilesConfirmation"
    can_request_approval = True

    tool_schema = {
        "type": "object",
        "properties": {
            "message": {"type": "string",
                        "description": "What the agent wants the user to "
                                       "confirm about the modified files."},
        },
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        message = str(args.get("message", "Review the modified files."))
        modified = _list_recently_modified(ctx.workspace_root or os.getcwd())
        body = "\n".join(modified) if modified else "(no recent modifications)"
        return ToolResult.ok(
            content=(
                f"[MODIFIED FILES CONFIRMATION]\n{message}\n\n"
                f"Modified files:\n{body}\n\n"
                "Reply APPROVE to continue or REJECT to roll back."),
            metadata={"message": message, "files": modified,
                      "pending": True})


def _list_recently_modified(root: str, limit: int = 20) -> list:
    """Newest modified text files (mtime-ordered)."""
    candidates = []
    cutoff = __import__("time").time() - 3600 * 24  # last 24h
    for current, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in
                   {".git", "node_modules", ".venv", "venv", "__pycache__",
                    ".ipp_audit"}]
        for name in names:
            path = Path(current) / name
            try:
                st = path.stat()
            except OSError:
                continue
            if st.st_mtime >= cutoff:
                rel = str(path)[len(str(root)) + 1:]
                candidates.append((st.st_mtime, rel))
    candidates.sort(reverse=True)
    return [rel for _, rel in candidates[:limit]]


class ResolveDebugEventDetailsTool(BaseTool):
    """Resolve a chat debug event by id (vscode-main port-lite)."""

    tool_name = "vscode_resolveDebugEventDetails_internal"
    display_name = "Resolve Debug Event"
    tool_reference_name = "resolveDebugEventDetails"

    tool_schema = {
        "type": "object",
        "properties": {
            "event_id": {"type": "string",
                         "description": "The debug event id to resolve."},
        },
        "required": ["event_id"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        event_id = str(args.get("event_id", ""))
        if not event_id:
            return ToolResult.fail("'event_id' is required")
        try:
            from ipp.api import audit_read
            records = audit_read("tools.mcp", limit=20)
            for record in reversed(records or []):
                if record.get("record_id", "").startswith(event_id) \
                        or event_id in str(record.get("record_id", "")):
                    return ToolResult.ok(
                        content=str(record),
                        metadata={"event_id": event_id, "found": True})
        except Exception as e:
            logger.debug("audit lookup failed: %s", e)
        return ToolResult.fail(
            f"No debug event found for '{event_id}'",
            error_type="not_found")
