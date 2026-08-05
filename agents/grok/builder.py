# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/builder.py — AgentBuilder: Fluent Construction API (Grok-style)

Ported from Rust: xai-grok-agent/src/builder.rs

Provides a fluent builder API for constructing GrokEngine instances with
all 50+ configuration options that Grok supports.

Usage:
    from agents.grok.builder import AgentBuilder
    engine = (AgentBuilder()
        .with_name("my-agent")
        .with_tools(["read_file", "write_file", "grep_search"])
        .with_permission_mode("accept_edits")
        .with_memory_enabled(True)
        .with_subagents_enabled(True)
        .build())
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from .definition import (
    AgentDefinition, PermissionMode, PromptMode,
    PromptAudience, TemplateOverride,
)
from .engine import GrokEngine, AgentMode
from .reminders import ReminderPolicy, TodoNudgeConfig, TodoGateConfig
from .compaction import CompactionPolicy


class AgentBuilder:
    """Fluent builder for GrokEngine instances.

    Ported from: Rust AgentBuilder (all 50+ with_* methods).

    Pattern:
        builder = AgentBuilder()
        builder.with_name("explorer").with_tools(["read_file", "grep_search"])
        engine = builder.build()
    """

    def __init__(self):
        # ── Identity ──────────────────────────────────────────────────
        self._name: str = "grok"
        self._description: str = ""
        self._prompt_audience: PromptAudience = PromptAudience.PRIMARY

        # ── Prompt configuration ──────────────────────────────────────
        self._prompt_mode: PromptMode = PromptMode.EXTEND
        self._prompt_body: Optional[str] = None
        self._custom_system_prompt: Optional[str] = None
        self._template_override: TemplateOverride = TemplateOverride.NONE
        self._system_prompt_label: str = "Grok"
        self._role_instructions: str = ""
        self._persona_instructions: str = ""
        self._persona_summaries: list[str] = []

        # ── Tools ─────────────────────────────────────────────────────
        self._tools: list[str] = []
        self._disallowed_tools: list[str] = []
        self._toolset_preset: str = "grok-build"
        self._skill_names: list[str] = []
        self._write_file_enabled: bool = True
        self._subagents_enabled: bool = True
        self._ask_user_question_enabled: bool = True
        self._subagent_toggle: bool = True

        # ── Permissions ───────────────────────────────────────────────
        self._permission_mode: PermissionMode = PermissionMode.DEFAULT

        # ── Model ─────────────────────────────────────────────────────
        self._model_override: Optional[str] = None
        self._task_model_slugs: list[str] = []
        self._context_window_tokens: int = 1_000_000

        # ── Memory ────────────────────────────────────────────────────
        self._memory_enabled: bool = False
        self._memory_global_path: str = ""
        self._memory_workspace_path: str = ""

        # ── Compaction ────────────────────────────────────────────────
        self._compaction_policy: Optional[CompactionPolicy] = None

        # ── Reminders ─────────────────────────────────────────────────
        self._reminder_policy: Optional[ReminderPolicy] = None

        # ── Mode ──────────────────────────────────────────────────────
        self._mode: AgentMode = AgentMode.AGENT
        self._autopilot: bool = False
        self._is_non_interactive: bool = False

        # ── Workspace ─────────────────────────────────────────────────
        self._workspace_root: str = ""
        self._working_directory: str = ""

        # ── Web ───────────────────────────────────────────────────────
        self._backend_search: bool = False

        # ── Config ────────────────────────────────────────────────────
        self._agents_md: bool = True
        self._mcp_max_output_bytes: int = 40000
        self._system_reminder_tag: str = "[SYSTEM REMINDER]"

    # ══════════════════════════════════════════════════════════════════
    # Identity methods
    # ══════════════════════════════════════════════════════════════════

    def with_name(self, name: str) -> "AgentBuilder":
        self._name = name
        return self

    def with_description(self, description: str) -> "AgentBuilder":
        self._description = description
        return self

    def with_prompt_audience(self, audience: PromptAudience) -> "AgentBuilder":
        self._prompt_audience = audience
        return self

    def with_role_instructions(self, instructions: str) -> "AgentBuilder":
        self._role_instructions = instructions
        return self

    def with_persona_instructions(self, instructions: str) -> "AgentBuilder":
        self._persona_instructions = instructions
        return self

    def with_persona_summaries(self, summaries: list[str]) -> "AgentBuilder":
        self._persona_summaries = summaries
        return self

    def with_system_prompt_label(self, label: str) -> "AgentBuilder":
        self._system_prompt_label = label
        return self

    # ══════════════════════════════════════════════════════════════════
    # Prompt methods
    # ══════════════════════════════════════════════════════════════════

    def with_prompt_mode(self, mode: str) -> "AgentBuilder":
        self._prompt_mode = PromptMode.from_str(mode)
        return self

    def with_prompt_body(self, body: str) -> "AgentBuilder":
        self._prompt_body = body
        return self

    def with_custom_system_prompt(self, prompt: str) -> "AgentBuilder":
        self._custom_system_prompt = prompt
        return self

    def with_template_override(self, override: str) -> "AgentBuilder":
        self._template_override = TemplateOverride.from_str(override)
        return self

    # ══════════════════════════════════════════════════════════════════
    # Tool methods
    # ══════════════════════════════════════════════════════════════════

    def with_tools(self, tools: list[str]) -> "AgentBuilder":
        self._tools = list(tools)
        return self

    def with_disallowed_tools(self, tools: list[str]) -> "AgentBuilder":
        self._disallowed_tools = list(tools)
        return self

    def with_toolset_preset(self, preset: str) -> "AgentBuilder":
        self._toolset_preset = preset
        return self

    def with_skill_names(self, names: list[str]) -> "AgentBuilder":
        self._skill_names = list(names)
        return self

    def with_write_file_enabled(self, enabled: bool) -> "AgentBuilder":
        self._write_file_enabled = enabled
        return self

    def with_subagents_enabled(self, enabled: bool) -> "AgentBuilder":
        self._subagents_enabled = enabled
        return self

    def with_ask_user_question_enabled(self, enabled: bool) -> "AgentBuilder":
        self._ask_user_question_enabled = enabled
        return self

    def with_subagent_toggle(self, enabled: bool) -> "AgentBuilder":
        self._subagent_toggle = enabled
        return self

    # ══════════════════════════════════════════════════════════════════
    # Permission methods
    # ══════════════════════════════════════════════════════════════════

    def with_permission_mode(self, mode: str) -> "AgentBuilder":
        self._permission_mode = PermissionMode.from_str(mode)
        return self

    # ══════════════════════════════════════════════════════════════════
    # Model methods
    # ══════════════════════════════════════════════════════════════════

    def with_model_override(self, model: str) -> "AgentBuilder":
        self._model_override = model
        return self

    def with_task_model_slugs(self, slugs: list[str]) -> "AgentBuilder":
        self._task_model_slugs = list(slugs)
        return self

    def with_context_window_tokens(self, tokens: int) -> "AgentBuilder":
        self._context_window_tokens = tokens
        return self

    # ══════════════════════════════════════════════════════════════════
    # Memory methods
    # ══════════════════════════════════════════════════════════════════

    def with_memory_enabled(self, enabled: bool) -> "AgentBuilder":
        self._memory_enabled = enabled
        return self

    def with_memory_paths(self, global_path: str = "", workspace_path: str = "") -> "AgentBuilder":
        self._memory_global_path = global_path
        self._memory_workspace_path = workspace_path
        return self

    # ══════════════════════════════════════════════════════════════════
    # Policy methods
    # ══════════════════════════════════════════════════════════════════

    def with_compaction_policy(self, policy: CompactionPolicy) -> "AgentBuilder":
        self._compaction_policy = policy
        return self

    def with_reminder_policy(self, policy: ReminderPolicy) -> "AgentBuilder":
        self._reminder_policy = policy
        return self

    # ══════════════════════════════════════════════════════════════════
    # Mode methods
    # ══════════════════════════════════════════════════════════════════

    def with_mode(self, mode: str) -> "AgentBuilder":
        mode_map = {"ask": AgentMode.ASK, "edit": AgentMode.EDIT,
                    "agent": AgentMode.AGENT, "plan": AgentMode.PLAN}
        self._mode = mode_map.get(mode, AgentMode.AGENT)
        return self

    def with_autopilot(self, enabled: bool) -> "AgentBuilder":
        self._autopilot = enabled
        return self

    def with_non_interactive(self, enabled: bool) -> "AgentBuilder":
        self._is_non_interactive = enabled
        return self

    # ══════════════════════════════════════════════════════════════════
    # Workspace methods
    # ══════════════════════════════════════════════════════════════════

    def with_workspace_root(self, root: str) -> "AgentBuilder":
        self._workspace_root = root
        return self

    def with_working_directory(self, cwd: str) -> "AgentBuilder":
        self._working_directory = cwd
        return self

    # ══════════════════════════════════════════════════════════════════
    # Web/search methods
    # ══════════════════════════════════════════════════════════════════

    def with_backend_search(self, enabled: bool) -> "AgentBuilder":
        self._backend_search = enabled
        return self

    # ══════════════════════════════════════════════════════════════════
    # Config methods
    # ══════════════════════════════════════════════════════════════════

    def with_agents_md(self, enabled: bool) -> "AgentBuilder":
        self._agents_md = enabled
        return self

    def with_mcp_max_output_bytes(self, bytes_val: int) -> "AgentBuilder":
        self._mcp_max_output_bytes = bytes_val
        return self

    def with_system_reminder_tag(self, tag: str) -> "AgentBuilder":
        self._system_reminder_tag = tag
        return self

    # ══════════════════════════════════════════════════════════════════
    # Build
    # ══════════════════════════════════════════════════════════════════

    def build_definition(self) -> AgentDefinition:
        """Build the AgentDefinition from builder state."""
        return AgentDefinition(
            name=self._name,
            description=self._description,
            prompt_mode=self._prompt_mode,
            prompt_body=self._prompt_body,
            system_prompt=self._custom_system_prompt,
            template_override=self._template_override,
            permission_mode=self._permission_mode,
            tools=self._tools,
            disallowed_tools=self._disallowed_tools,
            toolset_preset=self._toolset_preset,
            skill_names=self._skill_names,
            task_model_slugs=self._task_model_slugs,
            agents_md=self._agents_md,
        )

    def build(self) -> GrokEngine:
        """Build and return a configured GrokEngine."""
        engine = GrokEngine(
            definition=self.build_definition(),
            mode=self._mode,
            autopilot=self._autopilot,
            workspace_root=self._workspace_root,
        )
        if self._model_override:
            engine._model_id = self._model_override

        if self._compaction_policy:
            engine.compaction_engine.policy = self._compaction_policy

        if self._reminder_policy:
            engine.reminders.policy = self._reminder_policy

        return engine
