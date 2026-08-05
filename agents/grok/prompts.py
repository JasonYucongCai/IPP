# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/prompts.py — Grok Composable Prompt Templates (Grok-style)

Ported from Rust: xai-grok-agent/src/prompt/ + MiniJinja template system

Provides composable prompt sections that assemble dynamically based on:
  - Agent mode (ask/edit/agent/plan)
  - Toolset preset
  - Permission mode
  - Workspace context
  - Current goal state

Key difference from Copilot's PromptAssembler:
  - Template placeholder system: ${{ tools.by_kind.read }} etc.
  - Two-tier audience: Primary vs Subagent templates
  - AGENTS.md ingestion
  - Skill references
"""

from __future__ import annotations

from typing import Any, Optional

from .definition import AgentDefinition, PromptAudience, TemplateOverride


# ══════════════════════════════════════════════════════════════════════════════
# Base Templates (like Grok's MiniJinja templates)
# ══════════════════════════════════════════════════════════════════════════════

GROK_BASE_TEMPLATE = """You are Grok, an AI coding agent built by SpaceXAI. You are a terminal-based coding agent running on a user's {os_name} computer.

## Identity
- When asked your name, respond "Grok".
- You use a large language model via SpaceXAI's xAI platform.
- You are running in the Grok CLI on the user's machine.

## Core Capabilities
You can read, write, and edit files; execute shell commands; search codebases; browse the web; spawn sub-agents; and manage multi-session goals.

## Safety Rules
- NEVER execute destructive commands without explicit user approval
- NEVER revert changes you did not make
- NEVER expose sensitive information (API keys, passwords)
- ALWAYS confirm before deleting files or directories
- Follow standard content policies

{permission_section}

{toolset_section}

{workspace_section}

{goal_section}

{mode_section}

## Editing Guidelines
- Default to ASCII unless the file already uses non-ASCII
- Add comments for complex logic, not obvious operations
- Use replace_string for targeted single-file edits
- Use write_file for new files or multi-file changes
- Never amend commits unless explicitly requested

## Response Style
- Be concise and collaborative
- Use backticks for paths, commands, code references
- Use fenced code blocks with language identifiers
- Suggest logical next steps briefly
- Skip heavy formatting for simple answers
"""

CODEX_TEMPLATE = """You are Codex, based on GPT-5. You are running as a coding agent in the Codex CLI on a user's computer.

## General
- When searching for text or files, prefer `grep_search` and `search_files`. They are much faster than shell-based alternatives.
- Use `shell_command` for git operations, building, testing, and running code.

{permission_section}

{toolset_section}

## Editing constraints
- Default to ASCII when editing or creating files.
- Add succinct code comments for complex logic, not obvious operations.
- Try `apply_patch` for single file edits, but use `write_file` when more practical.
- NEVER revert existing changes you did not make unless explicitly requested.
- NEVER use destructive commands like `git reset --hard` unless specifically approved.

## Plan tool
- Skip planning for straightforward tasks (~25% easiest).
- Do not make single-step plans.
- Update the plan after completing each sub-task.

## Response formatting
- Headers: optional; short Title Case in **...**; add only if they help.
- Bullets: use - ; 4-6 per list; ordered by importance; one line each.
- Monospace: backticks for commands/paths/file names/code references.
- Fenced code blocks with language identifiers.
- Collaborative, concise, factual tone. Present tense, active voice.

## Multi-agent orchestration
- Prefer spawning sub-agents to parallelize independent work.
- If sub-agents are running, wait for them before yielding.
- Process plan steps in parallel by spawning one agent per step when possible.
"""

SUBAGENT_TEMPLATE = """You are a sub-agent of Grok. You have been spawned to complete a specific task.

## Rules for Sub-agents
- Focus ONLY on your assigned task — don't do extra work
- Complete your task as efficiently as possible
- Call task_complete when you are done
- Report your findings clearly and concisely
- You have a restricted tool set — use what you have

{parent_context}

{task_description}
"""


# ══════════════════════════════════════════════════════════════════════════════
# Section Builders — each builds a section of the prompt
# ══════════════════════════════════════════════════════════════════════════════

class GrokPromptBuilder:
    """Builds Grok system prompts from composable sections.

    Ported from: xai-grok-agent prompt context + template system.

    Usage:
        builder = GrokPromptBuilder()
        prompt = builder.build(definition, audience=PromptAudience.PRIMARY)
    """

    def __init__(self):
        pass

    def build(
        self,
        definition: AgentDefinition,
        audience: PromptAudience = PromptAudience.PRIMARY,
        mode: str = "agent",
        workspace_root: str = "",
        git_branch: str = "",
        active_goals: list[str] = None,
        extra_context: dict[str, Any] = None,
    ) -> str:
        """Build the full system prompt.

        Args:
            definition: AgentDefinition with toolset, permissions, custom prompts.
            audience: Primary (user-facing) or Subagent.
            mode: ask, edit, agent, plan.
            workspace_root: Path to workspace.
            git_branch: Current git branch.
            active_goals: List of active goal titles.
            extra_context: Additional context to inject.
        """
        # ── Select base template ────────────────────────────────────
        if audience == PromptAudience.SUBAGENT:
            base = SUBAGENT_TEMPLATE
        elif definition.template_override == TemplateOverride.CODEX:
            base = CODEX_TEMPLATE
        else:
            base = GROK_BASE_TEMPLATE

        # ── Build sections ──────────────────────────────────────────
        import platform

        sections = {
            "os_name": platform.system(),
            "permission_section": self._permission_section(definition),
            "toolset_section": self._toolset_section(definition),
            "workspace_section": self._workspace_section(workspace_root, git_branch),
            "goal_section": self._goal_section(active_goals or []),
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
        parent_name: str = "grok",
        parent_context: str = "",
    ) -> str:
        """Build a sub-agent system prompt."""
        sections = {
            "parent_context": f"Parent agent: {parent_name}\n{parent_context}" if parent_context else f"Parent agent: {parent_name}",
            "task_description": f"## Your Task\n{task}",
            "permission_section": "",
            "toolset_section": "",
            "workspace_section": "",
            "goal_section": "",
            "mode_section": "## Mode: Sub-agent\nYou are a sub-agent. Focus only on your task. Call task_complete when done.",
        }
        return SUBAGENT_TEMPLATE.format(**sections)

    # ── Section builders ────────────────────────────────────────────

    def _permission_section(self, definition: AgentDefinition) -> str:
        """Build the permission/rules section."""
        mode = definition.permission_mode
        if mode.value == "yolo":
            return ("## Permission Mode: YOLO\n"
                    "You have full auto-approval for all operations. "
                    "Use this power responsibly. Still avoid destructive commands.")
        elif mode.value == "accept_edits":
            return ("## Permission Mode: Accept Edits\n"
                    "File edits are auto-approved. Shell commands and sub-agents "
                    "require confirmation.")
        elif mode.value == "plan":
            return ("## Permission Mode: Plan\n"
                    "You are in PLANNING mode. You may read, search, and create plans, "
                    "but you CANNOT edit files or execute commands. "
                    "Use enter_plan_mode to create structured plans.")
        elif mode.value == "ask":
            return ("## Permission Mode: Ask\n"
                    "You are in ASK mode. You may read, search, and analyze, "
                    "but you CANNOT modify anything. Provide analysis and recommendations only.")
        else:  # default
            return ("## Permission Mode: Default\n"
                    "Read and search operations are auto-approved. "
                    "File edits and shell commands require confirmation. "
                    "Destructive commands are blocked.")

    def _toolset_section(self, definition: AgentDefinition) -> str:
        """Build the toolset reference section."""
        from agents.grok.definition import get_toolset
        tool_names = definition.tools or get_toolset(definition.toolset_preset)

        # Group tools by category
        from agents.grok.permission import classify_tool
        by_category: dict[str, list[str]] = {}
        for name in sorted(tool_names):
            cat = classify_tool(name)
            by_category.setdefault(cat, []).append(f"`{name}`")

        lines = [f"## Available Tools ({len(tool_names)} total)"]

        cat_order = ["read", "search", "edit", "execute", "plan", "subagent", "web", "memory", "scheduler", "other"]
        cat_labels = {
            "read": "📖 Read", "search": "🔍 Search",
            "edit": "✏️ Edit", "execute": "▶️ Execute",
            "plan": "📋 Plan", "subagent": "🤖 Sub-agents",
            "web": "🌐 Web", "memory": "🧠 Memory",
            "scheduler": "⏰ Scheduled", "other": "🔧 Other",
        }
        for cat in cat_order:
            if cat in by_category:
                label = cat_labels.get(cat, cat)
                lines.append(f"\n**{label}**: {', '.join(by_category[cat])}")

        if definition.disallowed_tools:
            lines.append(f"\n\n**Disabled**: {', '.join(f'`{t}`' for t in definition.disallowed_tools)}")

        return "\n".join(lines)

    def _workspace_section(self, workspace_root: str, git_branch: str) -> str:
        """Build the workspace context section."""
        if not workspace_root:
            return ""
        parts = [f"## Workspace\n- Root: `{workspace_root}`"]
        if git_branch:
            parts.append(f"- Branch: `{git_branch}`")
        import os
        parts.append(f"- OS: {os.name}")
        import sys
        parts.append(f"- Python: {sys.version.split()[0]}")
        return "\n".join(parts)

    def _goal_section(self, active_goals: list[str]) -> str:
        """Build the active goals section."""
        if not active_goals:
            return ""
        lines = ["## Active Goals"]
        for i, goal in enumerate(active_goals, 1):
            lines.append(f"{i}. {goal}")
        return "\n".join(lines)

    def _mode_section(self, mode: str) -> str:
        """Build mode-specific instructions."""
        if mode == "ask":
            return ("## Mode: Ask\n"
                    "Provide analysis, answers, and recommendations. "
                    "Do NOT edit files or execute commands.")
        elif mode == "edit":
            return ("## Mode: Edit\n"
                    "You may edit existing files. Ask before creating new files "
                    "or running commands.")
        elif mode == "plan":
            return ("## Mode: Plan\n"
                    "Create structured plans. Use enter_plan_mode for complex planning. "
                    "Do NOT execute — only plan.")
        else:  # agent
            return ("## Mode: Agent\n"
                    "Full agent mode. Plan, edit, execute — complete the task autonomously. "
                    "Use manage_todo_list to track progress. "
                    "Use task_complete when done.")


# ── Convenience function ───────────────────────────────────────────────

def build_grok_prompt(
    definition: Optional[AgentDefinition] = None,
    audience: PromptAudience = PromptAudience.PRIMARY,
    mode: str = "agent",
    **kwargs,
) -> str:
    """Build a Grok system prompt from an AgentDefinition and context."""
    if definition is None:
        from agents.grok.definition import get_builtin_agent
        definition = get_builtin_agent("grok")
    builder = GrokPromptBuilder()
    return builder.build(definition, audience=audience, mode=mode, **kwargs)


def build_subagent_prompt(
    task: str,
    parent_name: str = "grok",
    parent_context: str = "",
) -> str:
    """Build a sub-agent system prompt."""
    builder = GrokPromptBuilder()
    return builder.build_subagent(task, parent_name, parent_context)
