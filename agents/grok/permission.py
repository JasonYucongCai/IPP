# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/permission.py — Permission Checker & Sandbox Profiles (Grok-style)

Ported from Rust: xai-grok-sandbox + AgentDefinition permission modes

Provides:
  - PermissionChecker: evaluates tool permissions against mode + session cache
  - SandboxProfile: predefined sandbox profiles (workspace, read-only, strict, off)
  - PermissionCache: session-scoped approval tracking
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from .definition import PermissionMode

logger = logging.getLogger("codex.grok.permission")


# ══════════════════════════════════════════════════════════════════════════════
# Sandbox Profiles — ported from Rust xai-grok-sandbox
# ══════════════════════════════════════════════════════════════════════════════

class SandboxProfile(str, Enum):
    """Sandbox profiles matching Grok's built-in set."""
    WORKSPACE = "workspace"       # Read/write project dir, child network open
    DEVBOX = "devbox"            # Same as workspace but dev environment
    READ_ONLY = "read_only"      # Read filesystem, no writes, no network for children
    STRICT = "strict"            # Minimal read/write, no child network
    OFF = "off"                  # No sandboxing


@dataclass
class SandboxConfig:
    """Configuration for a sandbox profile."""
    profile: SandboxProfile = SandboxProfile.WORKSPACE
    read_paths: list[str] = field(default_factory=list)    # Extra read paths
    write_paths: list[str] = field(default_factory=list)   # Extra write paths
    allow_child_network: bool = True
    auto_allow_bash: bool = False                           # Auto-approve bash commands
    custom_rules: dict[str, str] = field(default_factory=dict)  # Tool → rule mapping


# ══════════════════════════════════════════════════════════════════════════════
# Tool Category Classification — used by PermissionChecker
# ══════════════════════════════════════════════════════════════════════════════

READ_TOOLS = {
    "read_file", "list_directory", "list_dir", "view_image", "current_time",
    "get_errors", "get_notebook_summary", "read_notebook_cell_output",
}

SEARCH_TOOLS = {
    "grep_search", "search_files", "file_search", "search_workspace_symbols",
    "find_test_files", "github_repo", "github_text_search",
    "get_changed_files", "read_project_structure", "codebase_search",
}

EDIT_TOOLS = {
    "write_file", "create_file", "create_directory", "apply_patch",
    "replace_string", "multi_replace_string", "insert_edit", "edit_file",
    "edit_notebook", "edit_notebook_file",
}

EXECUTE_TOOLS = {
    "shell_command", "run_in_terminal", "run_notebook_cell",
    "create_and_run_task", "kill_terminal",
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

HARMLESS_TOOLS = READ_TOOLS | SEARCH_TOOLS | PLAN_TOOLS | {
    "memory_read", "memory_write", "web_search", "fetch_webpage",
    "send_notification", "request_user_input", "ask_user_question",
    "scheduler_create", "scheduler_delete", "scheduler_list",
}


# ══════════════════════════════════════════════════════════════════════════════
# Permission Checker
# ══════════════════════════════════════════════════════════════════════════════

class PermissionDecision(Enum):
    ALLOW = "allow"
    DENY = "deny"
    ASK = "ask"                   # Need user confirmation
    ALLOW_FOR_SESSION = "allow_for_session"  # Grant for this session


@dataclass
class PermissionResult:
    """Result of a permission check."""
    decision: PermissionDecision
    reason: str = ""
    tool_name: str = ""


class PermissionChecker:
    """Evaluates tool permissions against the agent's permission mode.

    Ported from Rust: PermissionMode logic in xai-grok-agent.

    Usage:
        checker = PermissionChecker(mode=PermissionMode.DEFAULT)
        result = checker.check("shell_command", {"command": "rm -rf /"})
        if result.decision == PermissionDecision.ALLOW:
            ...execute...

    Decision logic:
      - YOLO: everything allowed
      - PLAN: only PLAN_TOOLS + READ_TOOLS allowed
      - ACCEPT_EDITS: EDIT_TOOLS auto-approved, EXECUTE_TOOLS need ask
      - ASK: only HARMLESS_TOOLS allowed
      - DEFAULT: EDIT_TOOLS + EXECUTE_TOOLS need ask, rest allowed
    """

    def __init__(
        self,
        mode: PermissionMode = PermissionMode.DEFAULT,
        sandbox: Optional[SandboxConfig] = None,
    ):
        self.mode = mode
        self.sandbox = sandbox or SandboxConfig()
        self._session_grants: dict[str, PermissionDecision] = {}
        self._deny_list: set[str] = set()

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

        # ── Deny list check (strongest signal) ──────────────────────
        if tool_name in self._deny_list:
            return PermissionResult(PermissionDecision.DENY,
                                   f"Tool '{tool_name}' is on the deny list",
                                   tool_name)

        # ── Session grants cache ────────────────────────────────────
        if tool_name in self._session_grants:
            return PermissionResult(self._session_grants[tool_name],
                                   "Previously granted for this session",
                                   tool_name)

        # ── YOLO mode: everything goes ─────────────────────────────
        if self.mode == PermissionMode.YOLO:
            return PermissionResult(PermissionDecision.ALLOW,
                                   "YOLO mode", tool_name)

        # ── PLAN mode: only planning + reading ─────────────────────
        if self.mode == PermissionMode.PLAN:
            allowed = PLAN_TOOLS | READ_TOOLS | SEARCH_TOOLS
            if tool_name in allowed:
                return PermissionResult(PermissionDecision.ALLOW,
                                       "Plan mode: allowed", tool_name)
            return PermissionResult(PermissionDecision.DENY,
                                   f"Plan mode blocks '{tool_name}'. Only planning and reading allowed.",
                                   tool_name)

        # ── ASK mode: only harmless tools ──────────────────────────
        if self.mode == PermissionMode.ASK:
            if tool_name in HARMLESS_TOOLS:
                return PermissionResult(PermissionDecision.ALLOW,
                                       "Ask mode: allowed", tool_name)
            return PermissionResult(PermissionDecision.DENY,
                                   f"Ask mode blocks '{tool_name}'. Read/search/plan only.",
                                   tool_name)

        # ── ACCEPT_EDITS: auto-approve edits, ask for execute ──────
        if self.mode == PermissionMode.ACCEPT_EDITS:
            if tool_name in HARMLESS_TOOLS | EDIT_TOOLS:
                return PermissionResult(PermissionDecision.ALLOW,
                                       "Accept-edits: auto-approved", tool_name)
            if tool_name in EXECUTE_TOOLS:
                return PermissionResult(PermissionDecision.ASK,
                                       f"Accept-edits: need confirmation for '{tool_name}'",
                                       tool_name)
            return PermissionResult(PermissionDecision.ALLOW,
                                   "Accept-edits: allowed", tool_name)

        # ── DEFAULT mode: ask for edits & execute ──────────────────
        if tool_name in HARMLESS_TOOLS:
            return PermissionResult(PermissionDecision.ALLOW,
                                   "Default: harmless tool", tool_name)
        if tool_name in EDIT_TOOLS | EXECUTE_TOOLS:
            # Additional check: dangerous shell commands
            if tool_name in EXECUTE_TOOLS:
                danger = self._detect_dangerous_command(args)
                if danger:
                    return PermissionResult(PermissionDecision.DENY,
                                           f"Dangerous command blocked: {danger}", tool_name)
            return PermissionResult(PermissionDecision.ASK,
                                   f"Default: confirmation needed for '{tool_name}'",
                                   tool_name)
        if tool_name in SUBAGENT_TOOLS:
            return PermissionResult(PermissionDecision.ASK,
                                   f"Default: confirmation needed for sub-agent '{tool_name}'",
                                   tool_name)

        return PermissionResult(PermissionDecision.ALLOW,
                               "Default: allowed", tool_name)

    # ── Dangerous command detection ─────────────────────────────────

    DANGEROUS_PATTERNS = [
        "rm -rf /", "rm -rf /*", "rm -rf ~",
        "dd if=", "mkfs.", ":(){ :|:& };:",  # fork bomb
        "> /dev/sda", "chmod 777 /",
        "git reset --hard", "git clean -fdx",
        "sudo rm", "sudo dd",
        "format c:", "del /f /s",
    ]

    def _detect_dangerous_command(self, args: dict) -> Optional[str]:
        """Check for dangerous shell commands. Returns the matched pattern."""
        command = args.get("command", "")
        if not command:
            return None
        command_lower = command.lower()
        for pattern in self.DANGEROUS_PATTERNS:
            if pattern.lower() in command_lower:
                return pattern
        return None

    # ── Session grants ────────────────────────────────────────────

    def grant(self, tool_name: str, decision: PermissionDecision = PermissionDecision.ALLOW_FOR_SESSION) -> None:
        """Grant permission for a tool for the rest of the session."""
        self._session_grants[tool_name] = decision

    def deny(self, tool_name: str) -> None:
        """Permanently deny a tool for this session."""
        self._deny_list.add(tool_name)

    def revoke(self, tool_name: str) -> None:
        """Revoke a previous grant."""
        self._session_grants.pop(tool_name, None)
        self._deny_list.discard(tool_name)

    def reset(self) -> None:
        """Reset all session grants."""
        self._session_grants.clear()
        self._deny_list.clear()

    def get_summary(self) -> dict:
        """Get a summary of permission state."""
        return {
            "mode": self.mode.value,
            "sandbox_profile": self.sandbox.profile.value,
            "session_grants": len(self._session_grants),
            "denied": len(self._deny_list),
            "grants": list(self._session_grants.keys()),
        }


# ══════════════════════════════════════════════════════════════════════════════
# Helper: detect tool kind (for categorization outside PermissionChecker)
# ══════════════════════════════════════════════════════════════════════════════

def classify_tool(tool_name: str) -> str:
    """Classify a tool into its category."""
    if tool_name in READ_TOOLS: return "read"
    if tool_name in SEARCH_TOOLS: return "search"
    if tool_name in EDIT_TOOLS: return "edit"
    if tool_name in EXECUTE_TOOLS: return "execute"
    if tool_name in SUBAGENT_TOOLS: return "subagent"
    if tool_name in PLAN_TOOLS: return "plan"
    if "memory" in tool_name: return "memory"
    if tool_name in ("web_search", "fetch_webpage"): return "web"
    if "scheduler" in tool_name: return "scheduler"
    return "other"
