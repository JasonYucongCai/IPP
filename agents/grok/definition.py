# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/definition.py — Agent Definition System (Grok-style)

Ported from Rust: xai-grok-agent/src/config.rs, agent.rs

Provides:
  - AgentDefinition: YAML/markdown-based agent config (like .grok/agents/*.md)
  - PermissionMode: execution safety levels
  - ToolsetPreset: named tool configurations (grok-build, codex, explore, plan, etc.)
  - ModelOverride: inherit or override model per agent
  - PromptMode: extend (add to base) or full (replace entirely)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


# ══════════════════════════════════════════════════════════════════════════════
# Enums — ported from Rust PermissionMode, ModelOverride, PromptMode
# ══════════════════════════════════════════════════════════════════════════════

class PermissionMode(Enum):
    """Execution safety level. Ported from xai-grok-agent PermissionMode."""
    DEFAULT = "default"           # Ask for confirmation on write/execute
    ACCEPT_EDITS = "accept_edits" # Auto-approve edits, ask for execute
    PLAN = "plan"                 # Plan mode: create plan first, then execute with approval
    ASK = "ask"                   # Read-only: no edits, no execution, only analysis
    YOLO = "yolo"                 # Auto-approve everything (dangerous!)
    CUSTOM = "custom"             # Custom permission rules

    @classmethod
    def from_str(cls, s: str) -> "PermissionMode":
        mapping = {
            "default": cls.DEFAULT, "accept_edits": cls.ACCEPT_EDITS,
            "accept-edits": cls.ACCEPT_EDITS, "plan": cls.PLAN,
            "ask": cls.ASK, "yolo": cls.YOLO, "custom": cls.CUSTOM,
        }
        return mapping.get(s.lower(), cls.DEFAULT)


class ModelOverride(Enum):
    """How to handle model selection per agent."""
    INHERIT = "inherit"           # Use the session's current model
    OVERRIDE = "override"         # Force a specific model

    @classmethod
    def from_str(cls, s: str) -> "ModelOverride":
        if s and s.lower() != "inherit":
            return cls.OVERRIDE
        return cls.INHERIT


class PromptMode(Enum):
    """How agent prompts compose with the base system prompt."""
    EXTEND = "extend"             # Append to base prompt
    FULL = "full"                 # Replace base prompt entirely

    @classmethod
    def from_str(cls, s: str) -> "ModelOverride":
        if s and s.lower() == "full":
            return cls.FULL
        return cls.EXTEND


class TemplateOverride(Enum):
    """Select base template for prompt rendering."""
    NONE = "none"                 # Use default Grok template
    CODEX = "codex"               # Use Codex-compatible template
    CUSTOM = "custom"             # Use a custom template

    @classmethod
    def from_str(cls, s: str) -> "TemplateOverride":
        if s and s.lower() == "codex":
            return cls.CODEX
        if s and s.lower() == "custom":
            return cls.CUSTOM
        return cls.NONE


class PromptAudience(Enum):
    """Controls which template variant is rendered."""
    PRIMARY = "primary"           # Main agent interacting with user
    SUBAGENT = "subagent"         # Sub-agent spawned for a task


# ══════════════════════════════════════════════════════════════════════════════
# Agent Definition — ported from Rust AgentDefinition
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class CompletionRequirement:
    """What constitutes task completion."""
    requires_task_complete_call: bool = True
    requires_explicit_confirmation: bool = False
    min_tool_calls: int = 0


@dataclass
class AgentDefinition:
    """Static agent configuration — parsed from YAML/markdown or code.

    Ported from: xai-grok-agent::AgentDefinition

    In Grok Rust, these are .grok/agents/*.md files with YAML frontmatter.
    In our Python port, they can also be created programmatically.
    """
    # ── Identity ──────────────────────────────────────────────────────
    name: str = "grok"
    description: str = "Grok — SpaceXAI's terminal-based AI coding agent"

    # ── Prompt configuration ──────────────────────────────────────────
    prompt_mode: PromptMode = PromptMode.EXTEND
    prompt_body: Optional[str] = None          # Extra instructions appended to base
    system_prompt: Optional[str] = None        # Full-mode: replaces base prompt
    template_override: TemplateOverride = TemplateOverride.NONE

    # ── Permission configuration ──────────────────────────────────────
    permission_mode: PermissionMode = PermissionMode.DEFAULT

    # ── Tool configuration ────────────────────────────────────────────
    tools: list[str] = field(default_factory=list)        # Tool allowlist (empty = all)
    disallowed_tools: list[str] = field(default_factory=list)
    toolset_preset: str = "grok-build"                    # Named toolset preset
    skill_names: list[str] = field(default_factory=list)  # Skills to load

    # ── Model configuration ───────────────────────────────────────────
    model: ModelOverride = ModelOverride.INHERIT
    model_override_name: str = ""                         # Model slug when OVERRIDE
    task_model_slugs: list[str] = field(default_factory=list)  # Models for task subagents

    # ── Sub-agent configuration ───────────────────────────────────────
    agents_md: bool = True                                # Load AGENTS.md
    carries_task_completion_discipline: bool = True       # Enforce task_complete call
    completion_requirement: Optional[CompletionRequirement] = None

    # ── Metadata ──────────────────────────────────────────────────────
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict) -> "AgentDefinition":
        """Parse from a dictionary (e.g., YAML frontmatter)."""
        return cls(
            name=d.get("name", "grok"),
            description=d.get("description", ""),
            prompt_mode=PromptMode.from_str(d.get("prompt_mode", "extend")),
            prompt_body=d.get("prompt_body"),
            system_prompt=d.get("system_prompt"),
            template_override=TemplateOverride.from_str(d.get("template_override", "none")),
            permission_mode=PermissionMode.from_str(d.get("permission_mode", "default")),
            tools=d.get("tools", []),
            disallowed_tools=d.get("disallowed_tools", []),
            toolset_preset=d.get("toolset_preset", "grok-build"),
            skill_names=d.get("skill_names", []),
            model=ModelOverride.from_str(d.get("model", "inherit")),
            model_override_name=d.get("model_override_name", ""),
            task_model_slugs=d.get("task_model_slugs", []),
            agents_md=d.get("agents_md", True),
            carries_task_completion_discipline=d.get("carries_task_completion_discipline", True),
            completion_requirement=(
                CompletionRequirement(**d["completion_requirement"])
                if "completion_requirement" in d else None
            ),
            metadata=d.get("metadata", {}),
        )

    def to_dict(self) -> dict:
        """Serialize to dictionary."""
        return {
            "name": self.name,
            "description": self.description,
            "prompt_mode": self.prompt_mode.value,
            "prompt_body": self.prompt_body,
            "template_override": self.template_override.value,
            "permission_mode": self.permission_mode.value,
            "tools": self.tools,
            "disallowed_tools": self.disallowed_tools,
            "toolset_preset": self.toolset_preset,
            "skill_names": self.skill_names,
            "model": self.model.value,
            "model_override_name": self.model_override_name,
            "task_model_slugs": self.task_model_slugs,
            "agents_md": self.agents_md,
            "carries_task_completion_discipline": self.carries_task_completion_discipline,
            "metadata": self.metadata,
        }


# ══════════════════════════════════════════════════════════════════════════════
# Toolset Presets — ported from xai-grok-agent/src/config.rs toolset_for_preset()
# ══════════════════════════════════════════════════════════════════════════════

TOOLSET_PRESETS: dict[str, list[str]] = {
    # ── Full Grok toolset (all available tools) ───────────────────────
    "grok-build": [
        # Read
        "read_file", "list_directory", "view_image", "current_time", "get_errors",
        # Search
        "grep_search", "search_files", "file_search", "codebase_search",
        # Edit
        "write_file", "create_file", "create_directory", "apply_patch",
        "replace_string", "multi_replace_string",
        # Execute
        "shell_command", "run_in_terminal", "kill_terminal",
        "create_and_run_task", "run_notebook_cell",
        # Plan
        "plan", "manage_todo_list", "task_complete",
        "enter_plan_mode", "exit_plan_mode",
        # Sub-agent
        "spawn_agent", "wait_agent", "list_agents", "cancel_agent",
        "send_subagent_message",
        # Memory
        "memory_read", "memory_write", "memory_search", "memory_get",
        # Web
        "web_search", "web_fetch", "fetch_webpage", "github_repo",
        "github_text_search",
        # Grok-specific
        "ask_user_question", "update_goal",
        "scheduler_create", "scheduler_delete", "scheduler_list",
        "workflow", "search_tool", "use_tool",
        # Utility
        "send_notification", "request_user_input",
        "get_vscode_api", "install_extension", "create_new_workspace",
    ],

    # ── Codex-compatible toolset (matches OpenAI Codex CLI) ───────────
    "codex": [
        "read_file", "list_directory", "search_files", "grep_search",
        "write_file", "create_directory", "apply_patch",
        "shell_command", "view_image", "current_time",
        "plan", "task_complete",
        "spawn_agent", "wait_agent", "list_agents", "cancel_agent",
        "memory_read", "memory_write", "web_search",
        "send_notification", "request_user_input",
    ],

    # ── Exploration (read-only) ───────────────────────────────────────
    "explore": [
        "read_file", "list_directory", "search_files", "grep_search",
        "file_search", "view_image", "get_errors", "get_vscode_api",
        "github_repo", "github_text_search", "fetch_webpage",
    ],

    # ── Plan-only (no execution) ──────────────────────────────────────
    "plan": [
        "plan", "manage_todo_list", "read_file", "list_directory",
        "grep_search", "search_files", "enter_plan_mode", "exit_plan_mode",
    ],

    # ── Orchestrator (coordination, no direct file ops) ───────────────
    "orchestrator": [
        "spawn_agent", "wait_agent", "list_agents", "cancel_agent",
        "plan", "manage_todo_list", "task_complete",
        "update_goal", "read_file", "grep_search",
    ],

    # ── Concise toolset (non-streaming variants, fewer tools) ─────────
    "concise": [
        "read_file", "write_file", "shell_command", "grep_search",
        "plan", "task_complete", "manage_todo_list",
    ],

    # ── Hashline toolset (hashline-based read/edit/search) ───────────
    "hashline": [
        "read_file", "grep_search", "replace_string",
        "write_file", "shell_command", "task_complete",
    ],

    # ── Minimal (absolute minimum) ────────────────────────────────────
    "minimal": [
        "read_file", "write_file", "shell_command", "task_complete",
    ],

    # ── Ask-only (no tools that modify anything) ──────────────────────
    "ask": [
        "read_file", "list_directory", "grep_search", "search_files",
        "view_image", "get_errors", "current_time",
        "web_search", "fetch_webpage", "memory_read",
    ],
}


def get_toolset(name: str) -> list[str]:
    """Get the tool list for a named preset."""
    return TOOLSET_PRESETS.get(name, TOOLSET_PRESETS["grok-build"])


def list_toolsets() -> list[dict]:
    """List all available toolset presets with descriptions."""
    descriptions = {
        "grok-build": "Full Grok toolset — all available tools",
        "codex": "Codex-compatible toolset — matches OpenAI Codex CLI",
        "explore": "Exploration mode — read-only tools for codebase analysis",
        "plan": "Plan-only mode — planning tools without execution",
        "orchestrator": "Orchestrator mode — sub-agent coordination",
        "concise": "Concise toolset — fewer tools for faster responses",
        "minimal": "Minimal toolset — absolute minimum tools",
        "ask": "Ask-only mode — no modification tools",
    }
    return [
        {"name": name, "tool_count": len(tools), "description": descriptions.get(name, "")}
        for name, tools in TOOLSET_PRESETS.items()
    ]


# ══════════════════════════════════════════════════════════════════════════════
# Built-in Agent Definitions — pre-configured agents like Grok's built-in set
# ══════════════════════════════════════════════════════════════════════════════

BUILTIN_AGENTS: dict[str, AgentDefinition] = {
    "grok": AgentDefinition(
        name="grok",
        description="Grok — SpaceXAI's terminal-based AI coding agent",
        toolset_preset="grok-build",
        permission_mode=PermissionMode.DEFAULT,
    ),
    "codex": AgentDefinition(
        name="codex",
        description="Codex-compatible agent matching OpenAI Codex CLI behavior",
        toolset_preset="codex",
        template_override=TemplateOverride.CODEX,
        permission_mode=PermissionMode.DEFAULT,
    ),
    "explore": AgentDefinition(
        name="explore",
        description="Read-only exploration agent for codebase analysis",
        toolset_preset="explore",
        permission_mode=PermissionMode.ACCEPT_EDITS,
    ),
    "plan": AgentDefinition(
        name="plan",
        description="Planning agent — creates structured plans without execution",
        toolset_preset="plan",
        permission_mode=PermissionMode.PLAN,
    ),
    "orchestrator": AgentDefinition(
        name="orchestrator",
        description="Orchestrator agent — coordinates sub-agents for complex tasks",
        toolset_preset="orchestrator",
        carries_task_completion_discipline=True,
    ),
    "concise": AgentDefinition(
        name="concise",
        description="Concise agent — faster responses with fewer tools",
        toolset_preset="concise",
    ),
    "ask": AgentDefinition(
        name="ask",
        description="Ask-only agent — answers questions without modifying files",
        toolset_preset="ask",
        permission_mode=PermissionMode.ACCEPT_EDITS,
    ),
}


def get_builtin_agent(name: str) -> Optional[AgentDefinition]:
    """Get a built-in agent definition by name."""
    return BUILTIN_AGENTS.get(name)


def list_builtin_agents() -> list[dict]:
    """List all built-in agent definitions."""
    return [
        {"name": a.name, "description": a.description,
         "tool_count": len(get_toolset(a.toolset_preset)),
         "permission_mode": a.permission_mode.value}
        for a in BUILTIN_AGENTS.values()
    ]
