# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/claude/permission.py — Claude Code Permission Checker

Ported from: Anthropic Claude Code CLI permission system (TypeScript → Python)

Claude Code's permission system differs from Grok's:
  - 6 modes: Default, AcceptEdits, Plan, Ask, Yolo, Bypass
  - Tool category classification for auto-approval decisions
  - Session-scoped grant caching
  - Deny-list support
  - Custom permission rules per tool
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from .definition import PermissionMode

logger = logging.getLogger("codex.claude.permission")


# ══════════════════════════════════════════════════════════════════════════════
# Sandbox Profiles
# ══════════════════════════════════════════════════════════════════════════════

class ClaudeSandboxProfile(str, Enum):
    """Sandbox profiles matching Claude Code's security levels."""
    WORKSPACE = "workspace"
    READ_ONLY = "read_only"
    STRICT = "strict"
    OFF = "off"


@dataclass
class ClaudeSandboxConfig:
    """Sandbox configuration."""
    profile: ClaudeSandboxProfile = ClaudeSandboxProfile.WORKSPACE
    read_paths: list[str] = field(default_factory=list)
    write_paths: list[str] = field(default_factory=list)
    allow_child_network: bool = True
    auto_allow_bash: bool = False
    custom_rules: dict[str, str] = field(default_factory=dict)


# ══════════════════════════════════════════════════════════════════════════════
# Tool Category Classification
# ══════════════════════════════════════════════════════════════════════════════

READ_TOOLS = {
    "read_file", "list_directory", "list_dir", "view_image", "current_time",
    "get_errors", "get_notebook_summary", "read_notebook_cell_output",
}

SEARCH_TOOLS = {
    "grep_search", "search_files", "file_search", "search_workspace_symbols",
    "github_repo", "github_text_search",
    "session_store_sql",
}

EDIT_TOOLS = {
    "write_file", "create_file", "create_directory", "apply_patch",
    "replace_string", "multi_replace_string", "insert_edit", "edit_file",
    "edit_notebook", "edit_notebook_file",
}

EXECUTE_TOOLS = {
    "shell_command", "run_in_terminal", "run_notebook_cell",
    "create_and_run_task", "kill_terminal", "get_task_output",
}

SUBAGENT_TOOLS = {
    "spawn_agent", "wait_agent", "list_agents", "cancel_agent",
    "search_subagent", "explore_subagent", "switch_agent",
    "execution_subagent",
}

PLAN_TOOLS = {
    "plan", "manage_todo_list", "task_complete",
    "enter_plan_mode", "exit_plan_mode", "get_plan_status",
    "update_goal", "get_goal_status",
}

MEMORY_TOOLS = {
    "memory_read", "memory_write", "resolve_memory_file_uri",
}

WEB_TOOLS = {
    "web_search", "fetch_webpage", "web_fetch",
}

HARMLESS_TOOLS = (READ_TOOLS | SEARCH_TOOLS | PLAN_TOOLS | MEMORY_TOOLS |
                  WEB_TOOLS | {
                      "send_notification", "request_user_input",
                      "ask_user_question",
                      "scheduler_create", "scheduler_delete", "scheduler_list",
                  })

DESTRUCTIVE_TOOLS = {
    # Tools that can delete or irreversibly modify
    "shell_command", "run_in_terminal",
}

# Tools that modify filesystem
FILESYSTEM_MODIFY_TOOLS = EDIT_TOOLS | {"create_directory"}


def classify_tool(tool_name: str) -> str:
    """Classify a tool into its category."""
    if tool_name in READ_TOOLS:
        return "read"
    if tool_name in SEARCH_TOOLS:
        return "search"
    if tool_name in EDIT_TOOLS:
        return "edit"
    if tool_name in EXECUTE_TOOLS:
        return "execute"
    if tool_name in SUBAGENT_TOOLS:
        return "subagent"
    if tool_name in PLAN_TOOLS:
        return "plan"
    if tool_name in MEMORY_TOOLS:
        return "memory"
    if tool_name in WEB_TOOLS:
        return "web"
    return "other"


# ══════════════════════════════════════════════════════════════════════════════
# Permission Checker — Claude Code Style
# ══════════════════════════════════════════════════════════════════════════════

class PermissionDecision(Enum):
    ALLOW = "allow"
    DENY = "deny"
    ASK = "ask"
    ALLOW_FOR_SESSION = "allow_for_session"


@dataclass
class PermissionResult:
    """Result of a Claude permission check."""
    decision: PermissionDecision
    reason: str = ""
    tool_name: str = ""


class ClaudePermissionChecker:
    """Claude Code style permission checker.

    Decision logic by mode:
      - BYPASS: everything allowed, no checks
      - YOLO: everything allowed (logged)
      - PLAN: only PLAN_TOOLS + READ_TOOLS + SEARCH_TOOLS allowed
      - ACCEPT_EDITS: EDIT_TOOLS auto-approved, EXECUTE_TOOLS need ask
      - ASK: only HARMLESS_TOOLS allowed
      - DEFAULT: EDIT_TOOLS + EXECUTE_TOOLS need ask, rest allowed
      - CUSTOM: uses custom rules dict
    """

    def __init__(
        self,
        mode: PermissionMode = PermissionMode.DEFAULT,
        sandbox: Optional[ClaudeSandboxConfig] = None,
    ):
        self.mode = mode
        self.sandbox = sandbox or ClaudeSandboxConfig()
        self._session_grants: dict[str, PermissionDecision] = {}
        self._deny_list: set[str] = set()
        self._allow_list: set[str] = set()
        self._settings = None   # ClaudeSettings with permission rules

    # ── settings.json rules (real Claude Code precedence) ──────────

    def load_settings_rules(self, settings) -> None:
        """Attach parsed .claude/settings.json permission rules.

        Rule precedence (the real Claude Code):
        explicit deny > explicit allow > ask > mode table.
        """
        self._settings = settings

    def _settings_decision(self, tool_name: str,
                           args: dict) -> Optional[PermissionResult]:
        if self._settings is None:
            return None
        verdict = self._settings.check(tool_name, args)
        if verdict is None:
            return None
        if verdict == "deny":
            return PermissionResult(
                PermissionDecision.DENY,
                f"settings.json deny rule matches '{tool_name}'",
                tool_name)
        if verdict == "allow":
            return PermissionResult(
                PermissionDecision.ALLOW,
                f"settings.json allow rule matches '{tool_name}'",
                tool_name)
        return PermissionResult(
            PermissionDecision.ASK,
            f"settings.json ask rule matches '{tool_name}'",
            tool_name)

    # ── Main check ───────────────────────────────────────────────────

    def check(self, tool_name: str, args: dict = None) -> PermissionResult:
        """Check if a tool is allowed to execute.

        Args:
            tool_name: The tool's registered name.
            args: Tool arguments (for contextual checks).

        Returns:
            PermissionResult with the decision.
        """
        args = args or {}

        # ── settings.json rules (strongest signal — real precedence) ─
        settings_decision = self._settings_decision(tool_name, args)
        if settings_decision is not None:
            if settings_decision.decision == PermissionDecision.ALLOW:
                return settings_decision
            if settings_decision.decision == PermissionDecision.DENY:
                return settings_decision
            # ASK from settings: surface it as ASK unless mode auto-denies
            if self.mode in (PermissionMode.ASK, PermissionMode.PLAN):
                return PermissionResult(
                    PermissionDecision.DENY,
                    (f"Mode {self.mode.value} blocks '{tool_name}' "
                     "(settings rule asked)"),
                    tool_name)
            return settings_decision

        # ── Explicit deny list (strongest signal) ────────────────────
        if tool_name in self._deny_list:
            return PermissionResult(
                PermissionDecision.DENY,
                f"Tool '{tool_name}' is on the deny list",
                tool_name,
            )

        # ── Explicit allow list (bypasses mode checks) ──────────────
        if tool_name in self._allow_list:
            return PermissionResult(
                PermissionDecision.ALLOW,
                f"Tool '{tool_name}' is on the allow list",
                tool_name,
            )

        # ── Session grants cache ────────────────────────────────────
        if tool_name in self._session_grants:
            return PermissionResult(
                self._session_grants[tool_name],
                "Previously granted for this session",
                tool_name,
            )

        # ── BYPASS mode: no checks ──────────────────────────────────
        if self.mode == PermissionMode.BYPASS_PERMISSIONS:
            return PermissionResult(
                PermissionDecision.ALLOW, "Bypass mode", tool_name)

        # ── YOLO mode: everything goes ─────────────────────────────
        if self.mode == PermissionMode.YOLO:
            return PermissionResult(
                PermissionDecision.ALLOW, "YOLO mode", tool_name)

        # ── PLAN mode: only planning + reading ─────────────────────
        if self.mode == PermissionMode.PLAN:
            allowed = PLAN_TOOLS | READ_TOOLS | SEARCH_TOOLS | MEMORY_TOOLS
            if tool_name in allowed:
                return PermissionResult(
                    PermissionDecision.ALLOW, "Plan mode: allowed", tool_name)
            return PermissionResult(
                PermissionDecision.DENY,
                f"Plan mode blocks '{tool_name}'. Only planning/reading allowed.",
                tool_name,
            )

        # ── ASK mode: only harmless tools ──────────────────────────
        if self.mode == PermissionMode.ASK:
            if tool_name in HARMLESS_TOOLS:
                return PermissionResult(
                    PermissionDecision.ALLOW, "Ask mode: allowed", tool_name)
            return PermissionResult(
                PermissionDecision.DENY,
                f"Ask mode blocks '{tool_name}'. Read/search/plan only.",
                tool_name,
            )

        # ── ACCEPT_EDITS: auto-approve edits, ask for execute ──────
        if self.mode == PermissionMode.ACCEPT_EDITS:
            if tool_name in (HARMLESS_TOOLS | EDIT_TOOLS):
                return PermissionResult(
                    PermissionDecision.ALLOW,
                    "Accept-edits: auto-approved", tool_name)
            if tool_name in EXECUTE_TOOLS:
                return PermissionResult(
                    PermissionDecision.ASK,
                    f"Accept-edits: need confirmation for '{tool_name}'",
                    tool_name,
                )
            return PermissionResult(
                PermissionDecision.ALLOW, "Accept-edits: allowed", tool_name)

        # ── CUSTOM mode ────────────────────────────────────────────
        if self.mode == PermissionMode.CUSTOM:
            rule = self.sandbox.custom_rules.get(tool_name, "ask")
            if rule == "allow":
                return PermissionResult(
                    PermissionDecision.ALLOW, "Custom rule: allow", tool_name)
            elif rule == "deny":
                return PermissionResult(
                    PermissionDecision.DENY, "Custom rule: deny", tool_name)
            else:
                return PermissionResult(
                    PermissionDecision.ASK, "Custom rule: ask", tool_name)

        # ── DEFAULT mode: edit + execute need ask ──────────────────
        if tool_name in HARMLESS_TOOLS:
            return PermissionResult(
                PermissionDecision.ALLOW, "Default: harmless", tool_name)
        if tool_name in (EDIT_TOOLS | EXECUTE_TOOLS | SUBAGENT_TOOLS):
            return PermissionResult(
                PermissionDecision.ASK,
                f"Default: need confirmation for '{tool_name}'",
                tool_name,
            )
        return PermissionResult(
            PermissionDecision.ALLOW, "Default: allowed", tool_name)

    # ── Session grant management ─────────────────────────────────────

    def grant(self, tool_name: str, decision: PermissionDecision = PermissionDecision.ALLOW_FOR_SESSION) -> None:
        """Grant permission for a tool for the session."""
        self._session_grants[tool_name] = decision

    def revoke(self, tool_name: str) -> None:
        """Revoke a session grant."""
        self._session_grants.pop(tool_name, None)

    def add_to_deny_list(self, tool_name: str) -> None:
        """Add a tool to the deny list."""
        self._deny_list.add(tool_name)

    def add_to_allow_list(self, tool_name: str) -> None:
        """Add a tool to the allow list."""
        self._allow_list.add(tool_name)

    def remove_from_deny_list(self, tool_name: str) -> None:
        """Remove a tool from the deny list."""
        self._deny_list.discard(tool_name)

    def remove_from_allow_list(self, tool_name: str) -> None:
        """Remove a tool from the allow list."""
        self._allow_list.discard(tool_name)

    # ── Mode switching ───────────────────────────────────────────────

    def set_mode(self, mode: PermissionMode) -> None:
        """Switch permission mode."""
        self.mode = mode

    def reset(self) -> None:
        """Reset all state."""
        self._session_grants.clear()
        self._deny_list.clear()
        self._allow_list.clear()

    def get_summary(self) -> dict:
        """Get a summary of current permission state."""
        return {
            "mode": self.mode.value,
            "session_grants": list(self._session_grants.keys()),
            "deny_list": list(self._deny_list),
            "allow_list": list(self._allow_list),
        }
