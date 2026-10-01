# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/copilot/modes.py — Chat modes + permission levels (VS Code port)

Port of:
  vscode-main/src/vs/workbench/contrib/chat/common/chatModes.ts
  vscode-main/src/vs/workbench/contrib/chat/common/constants.ts

  ChatModeKind {Ask, Edit, Agent} — VS Code has NO Plan kind; Plan is an
  agent-host session mode. Our platform keeps `plan` as a custom mode.
  ChatPermissionLevel {Default, Assisted, AutoApprove, Autopilot} — tool
  auto-approval is controlled separately from the mode.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any, Optional


class ChatModeKind(enum.Enum):
    Ask = "ask"
    Edit = "edit"
    Agent = "agent"
    # Platform extension (agent-host 'plan' session mode)
    Plan = "plan"


class ChatPermissionLevel(enum.Enum):
    Default = "default"
    Assisted = "assisted"
    AutoApprove = "autoApprove"
    Autopilot = "autopilot"

    def is_auto_approve_level(self) -> bool:
        return self in (ChatPermissionLevel.AutoApprove,
                        ChatPermissionLevel.Autopilot)

    def is_autopilot_level(self) -> bool:
        return self == ChatPermissionLevel.Autopilot


def parse_permission_level(value) -> ChatPermissionLevel:
    if isinstance(value, ChatPermissionLevel):
        return value
    if value is None:
        return ChatPermissionLevel.Default
    key = str(value).strip().lower().replace("-", "_")
    mapping = {"default": ChatPermissionLevel.Default,
               "assisted": ChatPermissionLevel.Assisted,
               "auto_approve": ChatPermissionLevel.AutoApprove,
               "autoapprove": ChatPermissionLevel.AutoApprove,
               "autopilot": ChatPermissionLevel.Autopilot}
    return mapping.get(key, ChatPermissionLevel.Default)


@dataclass
class ChatModeInstructions:
    """Port-lite of IChatModeInstructions."""
    uri: str = ""
    name: str = ""
    content: str = ""
    tool_references: list = field(default_factory=list)
    allowed_subagents: list = field(default_factory=list)
    metadata: dict = field(default_factory=dict)


@dataclass
class ChatMode:
    """Port of IChatMode (chatModes.ts)."""
    kind: ChatModeKind
    name: str = ""
    label: str = ""
    description: str = ""
    is_builtin: bool = True
    mode_instructions: Optional[ChatModeInstructions] = None

    @property
    def telemetry_id(self) -> str:
        return self.kind.value


# The three built-in modes (chatModes.ts line 714)
BUILTIN_MODES: dict[ChatModeKind, ChatMode] = {
    ChatModeKind.Ask: ChatMode(
        kind=ChatModeKind.Ask, label="Ask", name="ask",
        description="Explore and understand your code"),
    ChatModeKind.Edit: ChatMode(
        kind=ChatModeKind.Edit, label="Edit", name="edit",
        description="Edit or refactor selected code"),
    ChatModeKind.Agent: ChatMode(
        kind=ChatModeKind.Agent, label="Agent", name="agent",
        description="Describe what to build"),
    ChatModeKind.Plan: ChatMode(
        kind=ChatModeKind.Plan, label="Plan", name="plan",
        description="Plan the work before executing",
        is_builtin=False),
}


def get_builtin_mode(kind) -> ChatMode:
    """Resolve a ChatModeKind (or string) to its built-in ChatMode."""
    if isinstance(kind, ChatModeKind):
        return BUILTIN_MODES.get(kind, BUILTIN_MODES[ChatModeKind.Agent])
    key = str(kind or "agent").strip().lower()
    for mode_kind, mode in BUILTIN_MODES.items():
        if mode_kind.value == key or mode.name == key:
            return mode
    return BUILTIN_MODES[ChatModeKind.Agent]
