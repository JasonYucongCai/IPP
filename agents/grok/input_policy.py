# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/input_policy.py — Input policy + synthetic reasons (Rust port)

Port of:
  grok-build-main/crates/codegen/xai-agent-lifecycle/src/send.rs (InputPolicy)
  grok-build-main/crates/codegen/xai-grok-sampling-types (SyntheticReason)
  grok-build-main/crates/common/xai-message-delivery-core (delivery envelopes)

InputPolicy classifies EVERY turn input (authority / turn boundary /
compaction class / queue visibility); SyntheticReason tags synthetic
messages so conversation assembly can place them KV-cache-safely.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any, Optional


# ══════════════════════════════════════════════════════════════════════════════
# InputPolicy — port of xai-agent-lifecycle InputPolicy
# ══════════════════════════════════════════════════════════════════════════════

class InputAuthority(enum.Enum):
    HumanIntent = "human_intent"
    ModelAuthoredUntrusted = "model_authored_untrusted"
    RuntimeControl = "runtime_control"


class TurnBoundary(enum.Enum):
    Conversational = "conversational"     # starts a new user turn
    MidTurn = "mid_turn"                  # injected mid-turn
    None_ = "none"


class InputAnalytics(enum.Enum):
    HumanPrompt = "human_prompt"
    AgentMessage = "agent_message"
    RuntimeWake = "runtime_wake"


class CompactionClass(enum.Enum):
    HumanAnchor = "human_anchor"
    ConversationalAgentAnchor = "conversational_agent_anchor"
    RuntimeEphemera = "runtime_ephemera"


class QueueVisibility(enum.Enum):
    VisibleProtected = "visible_protected"
    VisibleEditable = "visible_editable"
    Hidden = "hidden"


class ShutdownPolicy(enum.Enum):
    Drain = "drain"
    CancelWithProducer = "cancel_with_producer"
    DropEphemeral = "drop_ephemeral"


@dataclass
class InputPolicy:
    """Port of InputPolicy — per-turn input classification."""
    authority: InputAuthority = InputAuthority.HumanIntent
    turn_boundary: TurnBoundary = TurnBoundary.Conversational
    analytics: InputAnalytics = InputAnalytics.HumanPrompt
    compaction: CompactionClass = CompactionClass.HumanAnchor
    queue: QueueVisibility = QueueVisibility.VisibleProtected
    shutdown: ShutdownPolicy = ShutdownPolicy.Drain

    @classmethod
    def human_prompt(cls) -> "InputPolicy":
        return cls()

    @classmethod
    def interjection(cls) -> "InputPolicy":
        return cls(authority=InputAuthority.HumanIntent,
                   turn_boundary=TurnBoundary.MidTurn,
                   analytics=InputAnalytics.HumanPrompt,
                   compaction=CompactionClass.HumanAnchor,
                   queue=QueueVisibility.VisibleProtected)

    @classmethod
    def runtime_ephemera(cls, analytics: InputAnalytics =
                         InputAnalytics.RuntimeWake) -> "InputPolicy":
        return cls(authority=InputAuthority.RuntimeControl,
                   turn_boundary=TurnBoundary.MidTurn,
                   analytics=analytics,
                   compaction=CompactionClass.RuntimeEphemera,
                   queue=QueueVisibility.Hidden)

    @classmethod
    def agent_message(cls) -> "InputPolicy":
        return cls(authority=InputAuthority.ModelAuthoredUntrusted,
                   turn_boundary=TurnBoundary.Conversational,
                   analytics=InputAnalytics.AgentMessage,
                   compaction=CompactionClass.ConversationalAgentAnchor,
                   queue=QueueVisibility.VisibleProtected)


# ══════════════════════════════════════════════════════════════════════════════
# SyntheticReason — port of sampling-types SyntheticReason
# ══════════════════════════════════════════════════════════════════════════════

class SyntheticReason(enum.Enum):
    CompactionMeta = "compaction_meta"
    SystemReminder = "system_reminder"
    ProjectInstructions = "project_instructions"
    AutoContinue = "auto_continue"
    AutoRecovery = "auto_recovery"
    Interjection = "interjection"
    ParentAgentMessage = "parent_agent_message"
    GoalSummary = "goal_summary"
    StopHookFeedback = "stop_hook_feedback"
    WorkingDirectorySwitch = "working_directory_switch"


@dataclass
class SyntheticUserMessage:
    """A user-role message with a synthetic reason tag (cache-safe
    placement semantics from the Rust conversation assembly)."""
    content: str
    reason: SyntheticReason
    policy: InputPolicy = field(default_factory=InputPolicy.runtime_ephemera)

    def to_dict(self) -> dict:
        return {"role": "user", "content": self.content,
                "synthetic_reason": self.reason.value}


# ══════════════════════════════════════════════════════════════════════════════
# Message delivery — port of xai-message-delivery-core
# ══════════════════════════════════════════════════════════════════════════════

class Principal(enum.Enum):
    Human = "human"
    Agent = "agent"
    Runtime = "runtime"


class Operation(enum.Enum):
    Queue = "queue"
    Steer = "steer"
    Interject = "interject"
    InterruptAndSend = "interrupt_and_send"


class OperationSet:
    """Bitmask of allowed operations (Rust OperationSet)."""

    def __init__(self, *operations: Operation):
        self._allowed = set(operations)

    @classmethod
    def all(cls) -> "OperationSet":
        return cls(*list(Operation))

    def permits(self, operation: Operation) -> bool:
        return operation in self._allowed

    def to_dict(self) -> list:
        return [op.value for op in sorted(self._allowed, key=lambda o: o.value)]


@dataclass
class DeliveryEnvelope:
    """Typed envelope: principal × operation × content (Rust port)."""
    source: Principal
    operation: Operation
    content: str
    grant: Optional[str] = None

    def authorize(self, allowed: OperationSet) -> Optional[str]:
        """authorize_operation: permitted → content, else None."""
        return self.content if allowed.permits(self.operation) else None
