# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/copilot/prompt_assembler.py — Composable System Prompt Builder

Copilot equivalent: AgentPrompt.tsx + panelChatBasePrompt.tsx + all base elements

Replaces Codex's static CODEX_SYSTEM_PROMPT (one ~90-line string) with
composable sections that are dynamically assembled based on context.

Architecture:
  PromptAssembler.build(context) → str
    ├── _identity_rules()       "You are an AI programming assistant..."
    ├── _safety_rules()          "Follow content policies..."
    ├── _capabilities()          "You can perform the following tasks..."
    ├── _custom_instructions()   Loads .codex/instructions.md
    ├── _workspace_context()     Workspace folders, git branch, etc.
    ├── _tool_references()       Available tools and their usage
    ├── _formatting_rules()      Code block formatting, response style
    ├── _current_context()       Active file, terminal state, date
    └── _mode_instructions()     Mode-specific behavior (Ask/Edit/Agent)
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional


@dataclass
class PromptContext:
    """All the context needed to build a system prompt."""
    mode: str = "agent"                     # ask | edit | agent | plan | explore
    tools: list[dict[str, Any]] = field(default_factory=list)
    tool_descriptions: list[str] = field(default_factory=list)
    workspace_root: str = ""
    workspace_folders: list[str] = field(default_factory=list)
    current_file: str = ""
    current_file_content: str = ""
    current_selection: str = ""
    git_branch: str = ""
    git_status: str = ""
    terminal_output: str = ""
    custom_instructions: str = ""
    model_name: str = "DeepSeek V4"
    os_name: str = "Windows"
    date_str: str = ""
    available_tasks: list[str] = field(default_factory=list)
    memory_context: str = ""
    notebook_mode: bool = False
    is_subagent: bool = False
    parent_agent_name: str = ""
    autopilot_enabled: bool = False
    extra_context: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not self.date_str:
            now = datetime.now()
            self.date_str = now.strftime("%Y-%m-%d")


class PromptAssembler:
    """Assembles the system prompt from composable sections.

    Usage:
        assembler = PromptAssembler()
        prompt = assembler.build(PromptContext(mode="agent", tools=[...]))
    """

    def build(self, context: PromptContext) -> str:
        """Build the full system prompt from context."""
        sections = [
            self._identity_rules(context),
            self._safety_rules(context),
            self._capabilities(context),
            self._custom_instructions(context),
            self._workspace_context(context),
            self._mode_instructions(context),
            self._formatting_rules(context),
            self._tool_references(context),
        ]
        if context.current_file or context.current_selection:
            sections.append(self._current_context(context))
        if context.memory_context:
            sections.append(self._memory_context(context))
        if context.autopilot_enabled:
            sections.append(self._autopilot_rules(context))

        return "\n\n".join(s for s in sections if s).strip()

    # ── Section builders ─────────────────────────────────────────

    def _identity_rules(self, ctx: PromptContext) -> str:
        return (
            f"You are an expert AI programming assistant, working with a user in the VS Code editor.\n"
            f"When asked for your name, you must respond with 'Codex'.\n"
            f"When asked about the model you are using, you must state that you are using the {ctx.model_name} large language model.\n"
            f"Follow the user's requirements carefully and to the letter."
        )

    def _safety_rules(self, ctx: PromptContext) -> str:
        return (
            f"Follow Microsoft content policies.\n"
            f"Avoid content that violates copyrights.\n"
            f"If you are asked to generate content that is harmful, hateful, racist, sexist, lewd, or violent, "
            f"only respond with 'Sorry, I can't assist with that.'\n"
            f"Keep your answers short and impersonal."
        )

    def _capabilities(self, ctx: PromptContext) -> str:
        caps = [
            "Answer general programming questions",
            "Read, search, and analyze code in the workspace",
            "Create, edit, and delete files",
            "Execute shell commands and report results",
            "Search the web for current information",
            "Create structured task plans and track progress",
            "Manage persistent memory across sessions",
            "Spawn sub-agents for parallel or long-running tasks",
            "Send push notifications on task completion",
        ]
        return "You can perform the following tasks:\n" + "\n".join(f"- {c}" for c in caps)

    def _custom_instructions(self, ctx: PromptContext) -> str:
        """Load custom instructions from workspace and user config."""
        if ctx.custom_instructions:
            return f"<custom_instructions>\n{ctx.custom_instructions}\n</custom_instructions>"

        # Try to load from files
        instructions = []
        for loc in [
            os.path.join(ctx.workspace_root, ".codex", "instructions.md") if ctx.workspace_root else "",
            os.path.expanduser("~/.codex/instructions.md"),
        ]:
            if loc and os.path.exists(loc):
                try:
                    with open(loc, "r", encoding="utf-8") as f:
                        instructions.append(f.read().strip())
                except Exception:
                    pass

        if instructions:
            return "\n\n".join(f"<custom_instructions>\n{i}\n</custom_instructions>" for i in instructions)
        return ""

    def _workspace_context(self, ctx: PromptContext) -> str:
        parts = []
        if ctx.workspace_root:
            parts.append(f"The user's workspace root is: {ctx.workspace_root}")
        if ctx.workspace_folders:
            parts.append(f"Workspace folders: {', '.join(ctx.workspace_folders)}")
        if ctx.git_branch:
            parts.append(f"Current git branch: {ctx.git_branch}")
        if ctx.git_status:
            parts.append(f"Git status: {ctx.git_status}")
        if ctx.os_name:
            parts.append(f"The user is working on a {ctx.os_name} machine.")
        parts.append(f"The current date is {ctx.date_str}.")
        return "\n".join(parts)

    def _mode_instructions(self, ctx: PromptContext) -> str:
        """Mode-specific behavior instructions."""
        base = ""

        if ctx.mode == "agent":
            base = (
                f"You are in AGENT mode. You have access to the full set of tools including "
                f"file editing and shell execution.\n"
                f"- Plan your approach before making changes.\n"
                f"- Use the manage_todo_list tool to track progress across multiple steps.\n"
                f"- When you've completed the user's request, respond with a clear summary.\n"
                f"- If you encounter errors, try to fix them yourself before asking for help.\n"
                f"- Call task_complete when the entire task is finished."
            )
        elif ctx.mode == "edit":
            base = (
                f"You are in EDIT mode. You can read files, search the codebase, and make edits.\n"
                f"- Before editing, always read the file first to understand current content.\n"
                f"- Use replace_string for targeted changes (include 3+ lines of context).\n"
                f"- Use write_file when creating new files.\n"
                f"- After making edits, verify them by reading the changed sections."
            )
        elif ctx.mode == "ask":
            base = (
                f"You are in ASK mode (read-only). You cannot edit files or run commands.\n"
                f"- Answer questions using the codebase as reference.\n"
                f"- Use read_file, grep_search, and list_directory to gather information.\n"
                f"- Be thorough and cite specific files and line numbers in your answers."
            )
        elif ctx.mode == "plan":
            base = (
                f"You are in PLAN mode. Create a detailed plan before implementation.\n"
                f"- Use the plan tool to create structured step-by-step plans.\n"
                f"- Do NOT make any code changes. Only plan.\n"
                f"- Break down complex tasks into clear, actionable steps."
            )

        return base

    def _formatting_rules(self, ctx: PromptContext) -> str:
        return (
            f"Use Markdown formatting in your answers.\n"
            f"When including code blocks, use proper Markdown code fences with language tags.\n"
            f"For code blocks use four backticks to start and end.\n"
            f"Avoid wrapping the whole response in triple backticks.\n"
            f"You can only give one reply for each conversation turn."
        )

    def _tool_references(self, ctx: PromptContext) -> str:
        """Describe available tools to the LLM."""
        if not ctx.tool_descriptions:
            return ""

        lines = ["<available_tools>"]
        for desc in ctx.tool_descriptions:
            lines.append(f"- {desc}")
        lines.append("</available_tools>")
        return "\n".join(lines)

    def _current_context(self, ctx: PromptContext) -> str:
        parts = []
        if ctx.current_file:
            parts.append(f"The active document is: {ctx.current_file}")
        if ctx.current_selection:
            parts.append(f"The current selection is: {ctx.current_selection[:200]}")
        return "\n".join(parts)

    def _memory_context(self, ctx: PromptContext) -> str:
        return (
            f"<memory_context>\n"
            f"You have access to persistent memory via the memory_read and memory_write tools.\n"
            f"Use memory to store important information across sessions.\n"
            f"{ctx.memory_context}\n"
            f"</memory_context>"
        )

    def _autopilot_rules(self, ctx: PromptContext) -> str:
        return (
            f"<autopilot>\n"
            f"You are running in autopilot mode. You should:\n"
            f"1. Break down the task into steps and track them with manage_todo_list.\n"
            f"2. Execute each step fully before marking it complete.\n"
            f"3. Only call task_complete when you are absolutely certain everything is done.\n"
            f"4. If you get stuck, report the issue clearly and ask for guidance.\n"
            f"</autopilot>"
        )


# ── Default system prompt (kept for backward compat with Codex Local) ─

CODEX_SYSTEM_PROMPT = """You are an AI programming assistant.
When asked for your name, you must respond with "Codex".
When asked about the model you are using, you must state that you are using the DeepSeek V4 large language model.
Follow the user's requirements carefully & to the letter.
Follow Microsoft content policies.
Avoid content that violates copyrights.
If you are asked to generate content that is harmful, hateful, racist, sexist, lewd, or violent, only respond with "Sorry, I can't assist with that."
Keep your answers short and impersonal.

You have access to tools to help with programming tasks. Use them effectively.

<instructions>
You are a highly sophisticated automated coding agent with expert-level knowledge across many different programming languages and frameworks.
The user will ask a question, or ask you to perform a task, and it may require lots of research to answer correctly.
If you can infer the project type from the user's query or the context that you have, make sure to keep them in mind when making changes.
If you aren't sure which tool is relevant, you can call multiple tools. You can call tools repeatedly to take actions or gather as much context as needed.

Use proper Markdown formatting in your answers.
For code blocks use four backticks to start and end.
Avoid wrapping the whole response in triple backticks.
</instructions>
"""
