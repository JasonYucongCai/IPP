# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/claude/definition.py — Claude Agent Definition System

Ported from: Anthropic Claude Code CLI (TypeScript → Python)

Provides:
  - ClaudeDefinition: agent configuration with YAML/markdown support
  - PermissionMode: execution safety levels (Claude Code style)
  - ToolsetPreset: named tool configurations
  - ModelOverride: inherit or override model per agent
  - PromptMode: extend or full prompt replacement
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


# ══════════════════════════════════════════════════════════════════════════════
# Enums — Claude Code PermissionMode, ModelOverride, PromptMode
# ══════════════════════════════════════════════════════════════════════════════

class PermissionMode(Enum):
    """Execution safety level. Claude Code style permission modes."""
    DEFAULT = "default"           # Ask for confirmation on write/execute
    ACCEPT_EDITS = "accept_edits" # Auto-approve edits, ask for execute
    PLAN = "plan"                 # Plan mode: create plan first, execute with approval
    ASK = "ask"                   # Read-only: no edits, no execution
    YOLO = "yolo"                 # Auto-approve everything (dangerous!)
    BYPASS_PERMISSIONS = "bypass" # Skip all permission checks entirely
    CUSTOM = "custom"             # Custom permission rules

    @classmethod
    def from_str(cls, s: str) -> "PermissionMode":
        mapping = {
            "default": cls.DEFAULT, "accept_edits": cls.ACCEPT_EDITS,
            "accept-edits": cls.ACCEPT_EDITS, "plan": cls.PLAN,
            "ask": cls.ASK, "yolo": cls.YOLO,
            "bypass": cls.BYPASS_PERMISSIONS, "bypass_permissions": cls.BYPASS_PERMISSIONS,
            "custom": cls.CUSTOM,
        }
        return mapping.get(s.lower().replace("-", "_"), cls.DEFAULT)


class ModelOverride(Enum):
    """Model selection strategy per agent."""
    INHERIT = "inherit"
    OVERRIDE = "override"

    @classmethod
    def from_str(cls, s: str) -> "ModelOverride":
        if s and s.lower() != "inherit":
            return cls.OVERRIDE
        return cls.INHERIT


class PromptMode(Enum):
    """How agent prompts compose with the base system prompt."""
    EXTEND = "extend"  # Append to base
    FULL = "full"      # Replace entirely

    @classmethod
    def from_str(cls, s: str) -> "PromptMode":
        if s and s.lower() == "full":
            return cls.FULL
        return cls.EXTEND


class PromptAudience(Enum):
    """Controls which template variant is rendered."""
    PRIMARY = "primary"
    SUBAGENT = "subagent"


# ══════════════════════════════════════════════════════════════════════════════
# ClaudeDefinition — Agent Configuration
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class CompletionRequirement:
    """What constitutes task completion (Claude Code style)."""
    requires_task_complete_call: bool = True
    requires_explicit_confirmation: bool = False
    min_tool_calls: int = 0


@dataclass
class ClaudeDefinition:
    """Static agent configuration — Claude Code style.

    Claude Code agents are configured via .claude/agents/*.md files
    with YAML frontmatter, or programmatically.
    """
    # ── Identity ──────────────────────────────────────────────────────
    name: str = "claude"
    description: str = "Claude — Anthropic's terminal-based AI coding agent"

    # ── Prompt configuration ──────────────────────────────────────────
    prompt_mode: PromptMode = PromptMode.EXTEND
    prompt_body: Optional[str] = None
    system_prompt: Optional[str] = None

    # ── Permission configuration ──────────────────────────────────────
    permission_mode: PermissionMode = PermissionMode.DEFAULT

    # ── Tool configuration ────────────────────────────────────────────
    tools: list[str] = field(default_factory=list)
    disallowed_tools: list[str] = field(default_factory=list)
    toolset_preset: str = "claude-full"

    # ── Model configuration ───────────────────────────────────────────
    model: ModelOverride = ModelOverride.INHERIT
    model_override_name: str = ""

    # ── Sub-agent configuration ───────────────────────────────────────
    carries_task_completion_discipline: bool = True
    completion_requirement: Optional[CompletionRequirement] = None

    # ── Memory configuration ──────────────────────────────────────────
    load_claude_md: bool = True            # Load CLAUDE.md into context
    memory_tiers: list[str] = field(default_factory=lambda: ["user", "project", "local"])

    # ── Metadata ──────────────────────────────────────────────────────
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict) -> "ClaudeDefinition":
        """Parse from a dictionary (e.g., YAML frontmatter)."""
        return cls(
            name=d.get("name", "claude"),
            description=d.get("description", ""),
            prompt_mode=PromptMode.from_str(d.get("prompt_mode", "extend")),
            prompt_body=d.get("prompt_body"),
            system_prompt=d.get("system_prompt"),
            permission_mode=PermissionMode.from_str(d.get("permission_mode", "default")),
            tools=d.get("tools", []),
            disallowed_tools=d.get("disallowed_tools", []),
            toolset_preset=d.get("toolset_preset", "claude-full"),
            model=ModelOverride.from_str(d.get("model", "inherit")),
            model_override_name=d.get("model_override_name", ""),
            carries_task_completion_discipline=d.get(
                "carries_task_completion_discipline", True),
            completion_requirement=(
                CompletionRequirement(**d["completion_requirement"])
                if "completion_requirement" in d else None
            ),
            load_claude_md=d.get("load_claude_md", True),
            memory_tiers=d.get("memory_tiers", ["user", "project", "local"]),
            metadata=d.get("metadata", {}),
        )

    def to_dict(self) -> dict:
        """Serialize to dictionary."""
        return {
            "name": self.name,
            "description": self.description,
            "prompt_mode": self.prompt_mode.value,
            "prompt_body": self.prompt_body,
            "permission_mode": self.permission_mode.value,
            "tools": self.tools,
            "disallowed_tools": self.disallowed_tools,
            "toolset_preset": self.toolset_preset,
            "model": self.model.value,
            "model_override_name": self.model_override_name,
            "load_claude_md": self.load_claude_md,
            "memory_tiers": self.memory_tiers,
            "metadata": self.metadata,
        }


# ══════════════════════════════════════════════════════════════════════════════
# Claude Toolset Presets
# ══════════════════════════════════════════════════════════════════════════════

CLAUDE_TOOLSET_PRESETS: dict[str, list[str]] = {
    # ── Full Claude toolset ───────────────────────────────────────────
    "claude-full": [
        # Read
        "read_file", "list_directory", "view_image", "current_time", "get_errors",
        # Search
        "grep_search", "search_files", "file_search", "codebase_search",
        "github_repo", "github_text_search",
        # Edit
        "write_file", "create_file", "create_directory",
        "replace_string", "multi_replace_string",
        "apply_patch", "edit_notebook",
        # Execute
        "shell_command", "run_in_terminal", "kill_terminal",
        "create_and_run_task", "get_task_output",
        # Plan
        "manage_todo_list", "task_complete",
        "enter_plan_mode", "exit_plan_mode", "get_plan_status",
        # Sub-Agent
        "spawn_agent", "wait_agent", "list_agents", "cancel_agent",
        "run_subagent",
        # Memory
        "memory_read", "memory_write", "resolve_memory_file_uri",
        "claude_memory_read", "claude_memory_write", "claude_memory_list",
        # Web
        "web_search", "web_fetch", "fetch_webpage",
        # Interaction
        "ask_user_question", "request_user_input",
        # Utility
        "send_notification", "install_extension",
        "run_vscode_command", "get_vscode_api",
        "session_store_sql",
        "claude_grant_permission", "claude_revoke_permission",
        "claude_list_permissions",
        "vscode_get_modified_files_confirmation",
        # Native Claude Code CLI tool names
        "TodoWrite", "Task", "BashOutput", "KillShell", "KillTask",
        "AgentOutput", "AskUserQuestion", "NotebookEdit", "WebFetch",
        "WebSearch",
    ],

    # ── Explore (read-only analysis) ──────────────────────────────────
    "claude-explore": [
        "read_file", "list_directory", "view_image", "current_time", "get_errors",
        "grep_search", "search_files", "file_search",
        "github_repo", "github_text_search",
        "web_search", "web_fetch", "fetch_webpage",
        "session_store_sql",
    ],

    # ── Plan (planning without execution) ─────────────────────────────
    "claude-plan": [
        "read_file", "list_directory", "view_image", "current_time", "get_errors",
        "grep_search", "search_files", "file_search",
        "github_repo", "github_text_search",
        "manage_todo_list", "task_complete",
        "enter_plan_mode", "exit_plan_mode", "get_plan_status",
        "ask_user_question", "request_user_input",
        "web_search", "web_fetch", "fetch_webpage",
    ],

    # ── Agent (default agent mode with all tools) ─────────────────────
    "claude-agent": [
        "read_file", "list_directory", "view_image", "current_time", "get_errors",
        "grep_search", "search_files", "file_search", "codebase_search",
        "github_repo", "github_text_search",
        "write_file", "create_file", "create_directory",
        "replace_string", "multi_replace_string",
        "apply_patch", "edit_notebook",
        "shell_command", "run_in_terminal", "kill_terminal",
        "create_and_run_task", "get_task_output",
        "manage_todo_list", "task_complete",
        "spawn_agent", "wait_agent", "list_agents", "cancel_agent",
        "run_subagent",
        "memory_read", "memory_write", "resolve_memory_file_uri",
        "claude_memory_read", "claude_memory_write", "claude_memory_list",
        "web_search", "web_fetch", "fetch_webpage",
        "ask_user_question", "request_user_input",
        "send_notification",
        "TodoWrite", "Task", "BashOutput", "KillShell", "KillTask",
        "AgentOutput", "AskUserQuestion", "NotebookEdit", "WebFetch",
        "WebSearch",
    ],

    # ── Edit (code editing focused) ───────────────────────────────────
    "claude-edit": [
        "read_file", "list_directory", "view_image", "current_time", "get_errors",
        "grep_search", "search_files", "file_search",
        "write_file", "create_file", "create_directory",
        "replace_string", "multi_replace_string",
        "apply_patch", "edit_notebook",
        "shell_command", "run_in_terminal",
        "manage_todo_list", "task_complete",
    ],

    # ── Minimal ───────────────────────────────────────────────────────
    "claude-minimal": [
        "read_file", "list_directory",
        "grep_search", "search_files",
        "write_file", "create_file",
        "replace_string",
        "shell_command",
        "manage_todo_list", "task_complete",
    ],

    # ── Orchestrator (sub-agent coordination) ────────────────────────
    "claude-orchestrator": [
        "read_file", "list_directory",
        "grep_search", "search_files",
        "manage_todo_list", "task_complete",
        "spawn_agent", "wait_agent", "list_agents", "cancel_agent",
        "memory_read", "memory_write",
    ],

    # ── Concise (faster responses, fewer tools) ──────────────────────
    "claude-concise": [
        "read_file", "list_directory",
        "grep_search", "search_files",
        "write_file", "create_file",
        "replace_string",
        "shell_command",
        "manage_todo_list", "task_complete",
    ],
}


def get_toolset(name: str) -> list[str]:
    """Get tools for a named preset."""
    return CLAUDE_TOOLSET_PRESETS.get(name, CLAUDE_TOOLSET_PRESETS.get("claude-full", []))


def list_toolsets() -> list[str]:
    """List all available toolset preset names."""
    return list(CLAUDE_TOOLSET_PRESETS.keys())


# ══════════════════════════════════════════════════════════════════════════════
# Built-in Claude Agents
# ══════════════════════════════════════════════════════════════════════════════

CLAUDE_BUILTIN_AGENTS: dict[str, ClaudeDefinition] = {
    "claude": ClaudeDefinition(
        name="claude",
        description="Claude — Anthropic's AI coding agent. Full toolset, default permissions.",
        toolset_preset="claude-full",
        permission_mode=PermissionMode.DEFAULT,
    ),
    "claude-explore": ClaudeDefinition(
        name="claude-explore",
        description="Claude Explore — Read-only codebase analysis. No file modifications.",
        toolset_preset="claude-explore",
        permission_mode=PermissionMode.ASK,
    ),
    "claude-plan": ClaudeDefinition(
        name="claude-plan",
        description="Claude Plan — Planning mode. Create plans, search, read, but no edits.",
        toolset_preset="claude-plan",
        permission_mode=PermissionMode.PLAN,
    ),
    "claude-agent": ClaudeDefinition(
        name="claude-agent",
        description="Claude Agent — Full agentic mode with all tools available.",
        toolset_preset="claude-agent",
        permission_mode=PermissionMode.DEFAULT,
    ),
    "claude-edit": ClaudeDefinition(
        name="claude-edit",
        description="Claude Edit — Focused on code editing and modifications.",
        toolset_preset="claude-edit",
        permission_mode=PermissionMode.ACCEPT_EDITS,
    ),
    "claude-orchestrator": ClaudeDefinition(
        name="claude-orchestrator",
        description="Claude Orchestrator — Coordinates sub-agents for parallel work.",
        toolset_preset="claude-orchestrator",
        permission_mode=PermissionMode.DEFAULT,
    ),
}


def get_builtin_agent(name: str) -> Optional[ClaudeDefinition]:
    """Get a built-in Claude agent by name."""
    return CLAUDE_BUILTIN_AGENTS.get(name)


def list_builtin_agents() -> list[str]:
    """List all built-in Claude agent names."""
    return list(CLAUDE_BUILTIN_AGENTS.keys())
