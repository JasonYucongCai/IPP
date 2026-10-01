# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/copilot/confirmation_service.py — Tool confirmation (VS Code port)

Port of:
  vscode-main/.../chat/common/tools/languageModelToolsConfirmationService.ts

  • Pre/post confirmation actions with scope: session | workspace | profile
  • Combination keys: toolId:combination:<SHA-256(toolId + params)>
  • manageConfirmationPreferences — remember "always allow for session"
  • Per-tool confirmation contributions (toolCanManageConfirmation)

Session-scoped grants mirror the codex/claude approval caches.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from agents.copilot.protocol import (ConfirmedReason, ToolConfirmKind,
                                     ToolInvocation, combination_key)

logger = logging.getLogger("codex.confirmation")

SCOPE_SESSION = "session"
SCOPE_WORKSPACE = "workspace"
SCOPE_PROFILE = "profile"


@dataclass
class ConfirmationAction:
    """Port of ILanguageModelToolConfirmationActions entry."""
    label: str
    scope: str = SCOPE_SESSION
    detail: str = ""
    divider: bool = False

    def select(self) -> ConfirmedReason:
        return ConfirmedReason(ToolConfirmKind.LmServicePerTool,
                               selected_button=self.label)


class ToolConfirmationService:
    """Pre/post tool confirmation resolution + session grants."""

    def __init__(self):
        self._session_grants: dict = {}          # combination_key → scope
        self._workspace_grants: dict = {}
        self._profile_grants: dict = {}
        self._contributions: dict[str, Callable] = {}
        self._lock = threading.Lock()

    # ── contributions (per-tool confirm flow overrides) ─────────────────

    def register_confirmation_contribution(self, tool_name: str,
                                           contribution: Callable) -> None:
        self._contributions[tool_name] = contribution

    def tool_can_manage_confirmation(self, tool_name: str) -> bool:
        return tool_name in self._contributions

    # ── grant store ─────────────────────────────────────────────────────

    def _grants_for(self, scope: str) -> dict:
        return {SCOPE_SESSION: self._session_grants,
                SCOPE_WORKSPACE: self._workspace_grants,
                SCOPE_PROFILE: self._profile_grants}[scope]

    def store_grant(self, key: str, scope: str = SCOPE_SESSION) -> None:
        with self._lock:
            self._grants_for(scope)[key] = True

    def has_grant(self, key: str) -> bool:
        with self._lock:
            return (key in self._session_grants
                    or key in self._workspace_grants
                    or key in self._profile_grants)

    def reset(self, *, session: bool = True, workspace: bool = False,
              profile: bool = False) -> None:
        with self._lock:
            if session:
                self._session_grants.clear()
            if workspace:
                self._workspace_grants.clear()
            if profile:
                self._profile_grants.clear()

    # ── resolution ──────────────────────────────────────────────────────

    def get_pre_confirm_action(self, invocation: ToolInvocation,
                               ) -> Optional[ConfirmedReason]:
        """Port of getPreConfirmAction — session grants first."""
        key = combination_key(invocation.tool_id, invocation.parameters)
        if self.has_grant(key):
            return ConfirmedReason(ToolConfirmKind.LmServicePerTool,
                                   reason="previously approved for this "
                                          "session")
        return None

    def get_post_confirm_action(self, invocation: ToolInvocation,
                                ) -> Optional[ConfirmedReason]:
        return self.get_pre_confirm_action(invocation)

    def manage_confirmation_preferences(
            self, invocation: ToolInvocation,
            reason: ConfirmedReason,
            scope: str = SCOPE_SESSION) -> None:
        """Remember a grant — the 'Always allow' button."""
        key = combination_key(invocation.tool_id, invocation.parameters)
        self.store_grant(key, scope)

    def approve_for_session(self, invocation: ToolInvocation) -> ConfirmedReason:
        """The primary approve button with session-scoped memory."""
        reason = ConfirmedReason(ToolConfirmKind.LmServicePerTool,
                                 reason="approved for session")
        self.manage_confirmation_preferences(invocation, reason)
        return reason
