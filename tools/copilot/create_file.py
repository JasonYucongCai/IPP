# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/copilot/create_file.py — CreateFileTool

Port of Claude Code's Write tool create semantics + VS Code's create:
creates a NEW file and fails (with guidance) when the file already
exists — the counterpart of write_file (which overwrites).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from tools.copilot.tool_base import (BaseTool, EditTool, ToolContext,
                                     ToolResult)


class CreateFileTool(EditTool):
    """Create a new file (fails if it already exists — Claude Write)."""

    tool_name = "create_file"
    display_name = "Create File"
    tool_reference_name = "createFile"

    tool_schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string",
                     "description": "Path of the file to create (relative "
                                    "to the workspace root)."},
            "content": {"type": "string",
                        "description": "The complete file content."},
            "overwrite": {"type": "boolean",
                          "description": "If true, overwrite an existing "
                                         "file. Default false."},
        },
        "required": ["path", "content"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        raw_path = str(args.get("path", ""))
        content = str(args.get("content", ""))
        overwrite = bool(args.get("overwrite", False))
        if not raw_path:
            return ToolResult.fail("'path' is required")

        root = ctx.workspace_root or os.getcwd()
        path = Path(raw_path)
        if not path.is_absolute():
            path = Path(root) / path
        path = path.resolve()

        if path.exists() and not overwrite:
            return ToolResult.fail(
                f"File '{raw_path}' already exists. Use write_file to "
                "overwrite it, or pass overwrite=true.")

        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        except OSError as e:
            return ToolResult.fail(f"Failed to create '{raw_path}': {e}")

        size = len(content.encode("utf-8"))
        return ToolResult.ok(
            content=f"Created file: {raw_path} ({size:,} bytes)",
            metadata={"path": str(path), "bytes": size,
                      "created": True})
