# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/grok/question_tools.py — AskUserQuestion Tool (Grok-style)

Ported from Rust: xai-grok-tools/implementations/grok_build/ask_user_question.rs

Provides structured multi-choice questions to the user.
Unlike freeform "ask the user", this tool creates a clean UI with
predefined options, multi-select support, and optional freeform input.

Key differences from request_user_input:
  - Structured multiple-choice with predefined options
  - Multi-select support
  - Recommended/default option highlighting
  - Cleaner UI for the user
"""

from __future__ import annotations

from typing import Any

from tools.copilot.tool_base import BaseTool, ToolContext, ToolResult


class AskUserQuestionTool(BaseTool):
    """Ask the user structured questions with predefined options.

    This creates a clean multiple-choice interface instead of freeform text.
    The user can select from options or provide freeform input.

    Ported from: Grok's ask_user_question tool.
    """

    tool_name = "ask_user_question"
    display_name = "Ask User Question"
    tool_reference_name = "askUserQuestion"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {
            "questions": {
                "type": "array",
                "description": "List of questions to ask the user. Each question should have a header, the question text, and optional predefined options.",
                "items": {
                    "type": "object",
                    "properties": {
                        "header": {
                            "type": "string",
                            "description": "Short identifier for this question (max 50 chars). Used to map answers back.",
                            "maxLength": 50,
                        },
                        "question": {
                            "type": "string",
                            "description": "The question text to display. Keep concise, ideally one sentence (max 200 chars).",
                            "maxLength": 200,
                        },
                        "multi_select": {
                            "type": "boolean",
                            "description": "Allow selecting multiple options. Default: false.",
                        },
                        "allow_freeform": {
                            "type": "boolean",
                            "description": "Allow freeform text in addition to options. Default: true.",
                        },
                        "message": {
                            "type": "string",
                            "description": "Optional markdown message providing additional context below the question.",
                        },
                        "options": {
                            "type": "array",
                            "description": "Predefined answer choices.",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "label": {
                                        "type": "string",
                                        "description": "Display label (also used as the value).",
                                    },
                                    "description": {
                                        "type": "string",
                                        "description": "Optional secondary description text.",
                                    },
                                    "recommended": {
                                        "type": "boolean",
                                        "description": "Mark as the recommended/default option.",
                                    },
                                },
                                "required": ["label"],
                            },
                        },
                    },
                    "required": ["header", "question"],
                },
                "minItems": 1,
            },
        },
        "required": ["questions"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        questions = args.get("questions", [])

        if not questions:
            return ToolResult.fail("No questions provided")

        # Build formatted output for the user
        lines = ["# ❓ Questions from Grok\n"]

        for i, q in enumerate(questions, 1):
            header = q.get("header", f"Question {i}")
            question = q.get("question", "")
            multi = q.get("multi_select", False)
            allow_freeform = q.get("allow_freeform", True)
            message = q.get("message", "")
            options = q.get("options", [])

            lines.append(f"## {header}")
            lines.append(f"**{question}**")

            if message:
                lines.append(f"\n{message}")

            if options:
                sel_type = " (multi-select)" if multi else ""
                lines.append(f"\n*Options{sel_type}:*")
                for opt in options:
                    label = opt.get("label", "")
                    desc = opt.get("description", "")
                    recommended = opt.get("recommended", False)
                    marker = " ⭐ *recommended*" if recommended else ""
                    desc_str = f" — {desc}" if desc else ""
                    lines.append(f"- **{label}**{marker}{desc_str}")

            if allow_freeform:
                lines.append("\n*Or provide a freeform answer.*")

            lines.append("")

        lines.append("---")
        lines.append("ℹ️  Please answer each question above. The agent will use your responses to continue.")

        return ToolResult.ok(
            content="\n".join(lines),
            metadata={
                "question_count": len(questions),
                "headers": [q.get("header", "") for q in questions],
                "has_options": [bool(q.get("options")) for q in questions],
                "pending": True,
            },
        )
