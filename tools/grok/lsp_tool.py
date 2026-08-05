# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/grok/lsp_tool.py — LSP Tool (Grok-style)

Ported from Rust: xai-grok-tools/implementations/grok_build/lsp.rs

Provides LSP-based code navigation:
  - Go to definition
  - Find references
  - Hover information
  - Document symbols

This is a stub/launcher — actual LSP integration requires a running
language server process. This tool explains how to enable it.
"""

from __future__ import annotations

from typing import Any

from tools.copilot.tool_base import BaseTool, ToolContext, ToolResult


class LspTool(BaseTool):
    """LSP-based code navigation tool.

    Enables go-to-definition, find references, hover info, and symbols
    via the Language Server Protocol.

    Requires a configured language server. Supported servers:
      - Pylance (Python)
      - TypeScript/JavaScript
      - Rust Analyzer
      - gopls (Go)
    """

    tool_name = "lsp"
    display_name = "LSP Navigation"
    tool_reference_name = "lsp"
    deferred = True

    tool_schema = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["definition", "references", "hover", "symbols", "diagnostics"],
                "description": "The LSP action to perform.",
            },
            "file_path": {
                "type": "string",
                "description": "Path to the source file.",
            },
            "line": {
                "type": "integer",
                "description": "Line number (1-based) for definition/references/hover.",
            },
            "character": {
                "type": "integer",
                "description": "Character offset (1-based) for definition/references/hover.",
            },
        },
        "required": ["action", "file_path"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        action = args.get("action", "hover")
        file_path = args.get("file_path", "")
        line = args.get("line", 1)
        character = args.get("character", 1)

        # Check if Pylance tools are available (VS Code integration)
        try:
            # Try to use Pylance MCP tools if available
            if action == "definition":
                from tools.copilot.vscode_tools import SearchWorkspaceSymbolsTool
                # Fall through to stub
                pass
        except ImportError:
            pass

        return ToolResult.ok(
            content=(
                f"# 🔍 LSP: {action}\n\n"
                f"**File**: `{file_path}:{line}:{character}`\n\n"
                f"Full LSP integration requires a running language server.\n\n"
                f"**Available alternatives**:\n"
                f"- Use `grep_search` to find symbol references across the codebase\n"
                f"- Use `read_file` to read the file at a specific location\n"
                f"- Use `search_files` with glob patterns to find related files\n"
                f"- Use VS Code's built-in `Go to Definition` (F12) in the editor\n\n"
                f"To enable full LSP, configure a language server in your project settings."
            ),
            metadata={"action": action, "file_path": file_path, "status": "lsp_not_configured"},
        )
