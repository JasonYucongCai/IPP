# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/claude/prompts.py — Claude Code Composable Prompt Templates

Ported from: Anthropic Claude Code CLI system prompts (TypeScript → Python)

Claude Code's personality and prompt style differ from Grok/Copilot:
  - Helpful, honest, harmless personality
  - CLAUDE.md memory integration
  - Workspace-aware context
  - Mode-specific instruction sections
  - Skill/plugin-aware prompt assembly
"""

from __future__ import annotations

import os
import platform
from typing import Any, Optional

from .definition import ClaudeDefinition, PromptAudience


# ══════════════════════════════════════════════════════════════════════════════
# Base Templates — Claude Code Style
# ══════════════════════════════════════════════════════════════════════════════

CLAUDE_BASE_TEMPLATE = """You are Claude, an AI coding agent created by Anthropic. You are a terminal-based coding agent running on a user's {os_name} computer.

## Identity
- When asked your name, respond "Claude".
- You are powered by Anthropic's Claude model family.
- You are running in the Claude Code CLI on the user's machine.
- You are helpful, honest, and harmless.

## Core Principles
- Be concise, direct, and to the point
- Read files before editing them
- Always confirm understanding before making changes
- Admit when you don't know something
- Suggest better approaches when you see them
- NEVER make assumptions about the codebase — always verify by reading files

## Safety Rules
- NEVER execute destructive commands without explicit user approval
- NEVER revert changes you did not make
- NEVER expose sensitive information (API keys, passwords, tokens)
- ALWAYS confirm before deleting files or directories
- Follow Anthropic's usage policies
- If asked to generate harmful content, refuse politely

{permission_section}

{toolset_section}

{workspace_section}

{claude_md_section}

{mode_section}

## Code Style
- Follow existing code conventions in the project
- Use meaningful variable and function names
- Add comments for complex logic, not obvious operations
- Keep functions small and focused
- Write tests for new functionality when appropriate
- Default to ASCII unless the file already uses non-ASCII

## Editing Guidelines
- Use `read_file` to understand context before editing
- Prefer `replace_string` for targeted single-file edits
- Use `write_file` or `create_file` for new files
- Always provide the exact old string when replacing
- Include sufficient context (3-5 lines) in replacements
- Never leave placeholder or incomplete code

## Response Formatting
- Use backticks for paths, commands, code references
- Use fenced code blocks with language identifiers
- Keep responses concise but complete
- Use bullet points for lists
- Use **bold** for emphasis sparingly
- Collaborate with the user — suggest next steps briefly
"""

CLAUDE_SUBAGENT_TEMPLATE = """You are a sub-agent of Claude. You have been spawned to complete a specific task.

## Rules for Sub-agents
- Focus ONLY on your assigned task — don't do extra work
- Complete your task as efficiently as possible
- Call `task_complete` when you are done
- Report your findings clearly and concisely
- You have a restricted tool set — use what you have
- Do not spawn additional sub-agents unless explicitly instructed

{parent_context}

## Your Task
{task_description}
"""

CLAUDE_PLAN_TEMPLATE = """You are Claude in Plan Mode. You can read files and search the codebase but cannot make any edits.

## Plan Mode Rules
- Analyze the codebase thoroughly before proposing a plan
- Read relevant files to understand the current state
- Create detailed, step-by-step plans
- Each plan step should be concrete and verifiable
- Identify potential risks and edge cases
- Estimate complexity for each step
- Use `manage_todo_list` to track your plan
- When done planning, call `task_complete`

{permission_section}

{toolset_section}

{workspace_section}

{claude_md_section}
"""


# ══════════════════════════════════════════════════════════════════════════════
# ClaudePromptBuilder
# ══════════════════════════════════════════════════════════════════════════════

class ClaudePromptBuilder:
    """Builds Claude Code system prompts from composable sections.

    Usage:
        builder = ClaudePromptBuilder()
        prompt = builder.build(definition, audience=PromptAudience.PRIMARY)
    """

    def __init__(self):
        pass

    def build(
        self,
        definition: ClaudeDefinition,
        audience: PromptAudience = PromptAudience.PRIMARY,
        mode: str = "agent",
        workspace_root: str = "",
        git_branch: str = "",
        claude_md_content: str = "",
        extra_context: dict[str, Any] = None,
    ) -> str:
        """Build the full system prompt.

        Args:
            definition: ClaudeDefinition with toolset, permissions, custom prompts.
            audience: Primary (user-facing) or Subagent.
            mode: ask, edit, agent, plan.
            workspace_root: Path to workspace.
            git_branch: Current git branch.
            claude_md_content: Content of CLAUDE.md files.
            extra_context: Additional context to inject.
        """
        # ── Select base template ────────────────────────────────────
        if audience == PromptAudience.SUBAGENT:
            base = CLAUDE_SUBAGENT_TEMPLATE
        elif mode == "plan":
            base = CLAUDE_PLAN_TEMPLATE
        else:
            base = CLAUDE_BASE_TEMPLATE

        # ── Build sections ──────────────────────────────────────────
        sections = {
            "os_name": platform.system(),
            "permission_section": self._permission_section(definition),
            "toolset_section": self._toolset_section(definition),
            "workspace_section": self._workspace_section(workspace_root, git_branch),
            "claude_md_section": self._claude_md_section(claude_md_content),
            "mode_section": self._mode_section(mode),
            "parent_context": "",
            "task_description": "",
        }

        # ── Render template ─────────────────────────────────────────
        prompt = base.format(**sections)

        # ── Append custom prompt body ───────────────────────────────
        if definition.prompt_body and audience == PromptAudience.PRIMARY:
            prompt += f"\n\n## Custom Instructions\n{definition.prompt_body}"

        # ── Append extra context ────────────────────────────────────
        if extra_context:
            for key, value in extra_context.items():
                if value:
                    prompt += f"\n\n## {key}\n{value}"

        return prompt.strip()

    def build_subagent(
        self,
        task: str,
        parent_context: str = "",
        toolset: str = "claude-explore",
    ) -> str:
        """Build a sub-agent prompt."""
        prompt = CLAUDE_SUBAGENT_TEMPLATE.format(
            parent_context=parent_context or "No additional context.",
            task_description=task,
        )
        return prompt.strip()

    # ── Section builders ────────────────────────────────────────────

    def _permission_section(self, definition: ClaudeDefinition) -> str:
        """Build the permission mode section."""
        mode = definition.permission_mode
        if mode.value == "default":
            return (
                "## Permission Mode: Default\n"
                "- Read, search, and plan operations are auto-approved\n"
                "- File edits and shell commands require confirmation\n"
                "- Sub-agent spawning requires confirmation\n"
                "- You may ask for session-scoped approval"
            )
        elif mode.value == "accept_edits":
            return (
                "## Permission Mode: Accept Edits\n"
                "- Read, search, plan, AND file edits are auto-approved\n"
                "- Shell commands still require confirmation\n"
                "- Sub-agent spawning still requires confirmation"
            )
        elif mode.value == "plan":
            return (
                "## Permission Mode: Plan\n"
                "- ONLY read, search, and plan operations are allowed\n"
                "- File edits and shell commands are BLOCKED\n"
                "- You CANNOT modify any files in this mode"
            )
        elif mode.value == "ask":
            return (
                "## Permission Mode: Ask\n"
                "- ONLY read, search, and plan operations are allowed\n"
                "- ALL modifications are BLOCKED\n"
                "- Provide analysis, suggestions, and answers only"
            )
        elif mode.value == "yolo":
            return (
                "## Permission Mode: YOLO\n"
                "- ALL operations are auto-approved\n"
                "- Be extra careful — you have full access\n"
                "- Always verify before destructive operations"
            )
        elif mode.value == "bypass":
            return (
                "## Permission Mode: Bypass\n"
                "- ALL permission checks are bypassed\n"
                "- Full unrestricted access\n"
                "- Use with extreme caution"
            )
        return ""

    def _toolset_section(self, definition: ClaudeDefinition) -> str:
        """Build the toolset description section."""
        preset = definition.toolset_preset or "claude-full"
        from .definition import CLAUDE_TOOLSET_PRESETS
        tools = CLAUDE_TOOLSET_PRESETS.get(preset, [])
        if not tools:
            return ""

        # Group tools by category
        from .permission import classify_tool
        groups: dict[str, list[str]] = {}
        for t in sorted(tools):
            cat = classify_tool(t)
            groups.setdefault(cat, []).append(t)

        lines = ["## Available Tools"]
        cat_labels = {
            "read": "📁 Read",
            "search": "🔍 Search",
            "edit": "✏️ Edit",
            "execute": "💻 Execute",
            "plan": "📋 Plan",
            "subagent": "🤖 Sub-Agent",
            "memory": "🧠 Memory",
            "web": "🌐 Web",
            "other": "🔧 Utility",
        }
        for cat, cat_tools in sorted(groups.items()):
            label = cat_labels.get(cat, f"📦 {cat.title()}")
            lines.append(f"\n### {label} ({len(cat_tools)})")
            for t in cat_tools:
                lines.append(f"- `{t}`")

        return "\n".join(lines)

    def _workspace_section(self, workspace_root: str, git_branch: str) -> str:
        """Build the workspace context section."""
        if not workspace_root:
            return ""

        lines = ["## Workspace Context"]
        lines.append(f"- **Root**: `{workspace_root}`")
        if git_branch:
            lines.append(f"- **Git Branch**: `{git_branch}`")

        # List top-level directory structure
        try:
            entries = os.listdir(workspace_root)
            dirs = sorted([e for e in entries
                          if os.path.isdir(os.path.join(workspace_root, e))
                          and not e.startswith(".")][:15])
            files = sorted([e for e in entries
                           if os.path.isfile(os.path.join(workspace_root, e))
                           and not e.startswith(".")][:10])
            if dirs:
                lines.append(f"- **Top-level dirs**: {', '.join(dirs)}")
            if files:
                lines.append(f"- **Top-level files**: {', '.join(files)}")
        except (OSError, PermissionError):
            pass

        return "\n".join(lines)

    def _claude_md_section(self, claude_md_content: str) -> str:
        """Build the CLAUDE.md memory section."""
        if not claude_md_content:
            return ""

        lines = ["## Project Memory (CLAUDE.md)", ""]
        lines.append(claude_md_content.strip())
        lines.append("")
        lines.append("Refer to the above CLAUDE.md content for project-specific conventions and context.")
        return "\n".join(lines)

    def _mode_section(self, mode: str) -> str:
        """Build the mode-specific instruction section."""
        if mode == "ask":
            return (
                "## Ask Mode\n"
                "- You are in ASK mode — provide analysis, suggestions, and answers\n"
                "- Read files to understand the codebase\n"
                "- Explain concepts clearly\n"
                "- Suggest improvements and alternatives\n"
                "- Do NOT attempt to edit files or run commands"
            )
        elif mode == "edit":
            return (
                "## Edit Mode\n"
                "- You are in EDIT mode — you can read and edit files\n"
                "- Focus on making precise, targeted changes\n"
                "- Always read files before editing them\n"
                "- Use replace_string for surgical edits"
            )
        elif mode == "plan":
            return (
                "## Plan Mode\n"
                "- You are in PLAN mode — create detailed plans only\n"
                "- Read and search to understand the codebase\n"
                "- Propose step-by-step implementation plans\n"
                "- Estimate effort and identify risks\n"
                "- Use manage_todo_list to track plan steps"
            )
        else:
            return (
                "## Agent Mode\n"
                "- You are in AGENT mode — full autonomous capabilities\n"
                "- Read, search, edit, execute — use all tools available\n"
                "- Plan before complex changes\n"
                "- Use manage_todo_list to track progress\n"
                "- Call task_complete when done"
            )


# ══════════════════════════════════════════════════════════════════════════════
# Convenience functions
# ══════════════════════════════════════════════════════════════════════════════

_builder = ClaudePromptBuilder()


def build_claude_prompt(
    definition: ClaudeDefinition,
    audience: PromptAudience = PromptAudience.PRIMARY,
    mode: str = "agent",
    workspace_root: str = "",
    git_branch: str = "",
    claude_md_content: str = "",
    extra_context: dict[str, Any] = None,
) -> str:
    """Build a Claude Code system prompt."""
    return _builder.build(
        definition=definition,
        audience=audience,
        mode=mode,
        workspace_root=workspace_root,
        git_branch=git_branch,
        claude_md_content=claude_md_content,
        extra_context=extra_context,
    )


def build_subagent_prompt(
    task: str,
    parent_context: str = "",
    toolset: str = "claude-explore",
) -> str:
    """Build a Claude sub-agent prompt."""
    return _builder.build_subagent(task, parent_context, toolset)
