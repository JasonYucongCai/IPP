# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/codex/events.py — Protocol event model (Python port of Rust)

Faithful port of the Rust event/status layer:

  codex-rs/protocol/src/protocol.rs      →  EventMsg, AgentStatus,
                                            TurnAbortReason, ReviewDecision,
                                            AskForApproval, GranularApprovalConfig
  codex-rs/core/src/agent/status.rs      →  agent_status_from_event, is_final
  codex-rs/core/src/stream_events_utils  →  ToolCallEvent (UI-facing stream events)

The workflow control loop (session/turn.rs) emits these events; the
engine facade adapts them into the UI stream (`ToolCallEvent`).
"""

from __future__ import annotations

import enum
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional


# ══════════════════════════════════════════════════════════════════════════════
# AgentStatus — port of codex_protocol::protocol::AgentStatus
# ══════════════════════════════════════════════════════════════════════════════

class _StatusPayload:
    """A status variant carrying a payload (Rust enum-with-data).

    `AgentStatus.Completed(msg)` / `AgentStatus.Errored(msg)` create
    these — equality works against both payloads and plain members.
    """
    __slots__ = ("kind", "message")

    def __init__(self, kind, message=None):
        self.kind = kind
        self.message = message

    @property
    def name(self) -> str:
        return self.kind.name

    @property
    def value(self) -> str:
        return self.kind.value

    def __eq__(self, other):
        if isinstance(other, _StatusPayload):
            return self.kind == other.kind and self.message == other.message
        if isinstance(other, AgentStatus):
            return self.kind == other
        return NotImplemented

    def __hash__(self):
        return hash((self.kind, self.message))

    def __repr__(self):
        return f"AgentStatus.{self.kind.name}({self.message!r})"


class AgentStatus(enum.Enum):
    """Thread/agent lifecycle status (Rust AgentStatus)."""
    PendingInit = "pending_init"   # waiting for initialization
    Running = "running"            # a turn is currently running
    Interrupted = "interrupted"    # turn interrupted; more input possible
    Completed = "completed"        # done — carries the final assistant message
    Errored = "errored"            # errored — carries the message
    Shutdown = "shutdown"          # agent shut down
    NotFound = "not_found"

    def __call__(self, message=None):
        """Payload construction: AgentStatus.Completed('msg')."""
        return _StatusPayload(self, message)


# ══════════════════════════════════════════════════════════════════════════════
# TurnAbortReason — port of codex_protocol::protocol::TurnAbortReason
# ══════════════════════════════════════════════════════════════════════════════

class TurnAbortReason(enum.Enum):
    Interrupted = "interrupted"
    Replaced = "replaced"
    ReviewEnded = "review_ended"
    BudgetLimited = "budget_limited"


# ══════════════════════════════════════════════════════════════════════════════
# ReviewDecision — port of codex_protocol::protocol::ReviewDecision
# ══════════════════════════════════════════════════════════════════════════════

class ReviewDecision(enum.Enum):
    """User decision for an approval prompt (Rust ReviewDecision)."""
    Approved = "approved"
    ApprovedExecpolicyAmendment = "approved_execpolicy_amendment"
    ApprovedForSession = "approved_for_session"
    NetworkPolicyAmendment = "network_policy_amendment"
    Denied = "denied"
    TimedOut = "timed_out"
    Abort = "abort"

    def to_opaque_string(self) -> str:
        """Opaque (non-PII) decision label for telemetry."""
        return {
            ReviewDecision.Approved: "approved",
            ReviewDecision.ApprovedExecpolicyAmendment: "approved_with_amendment",
            ReviewDecision.ApprovedForSession: "approved_for_session",
            ReviewDecision.NetworkPolicyAmendment: "network_policy_amendment",
            ReviewDecision.Denied: "denied",
            ReviewDecision.TimedOut: "timed_out",
            ReviewDecision.Abort: "abort",
        }[self]


# Legacy engine enum — kept for backward compatibility with the pre-port API.
class ApprovalDecision(enum.Enum):
    APPROVED = "approved"
    APPROVED_FOR_SESSION = "approved_for_session"
    DENIED = "denied"
    PENDING = "pending"

    def to_review(self) -> ReviewDecision:
        return {
            ApprovalDecision.APPROVED: ReviewDecision.Approved,
            ApprovalDecision.APPROVED_FOR_SESSION: ReviewDecision.ApprovedForSession,
            ApprovalDecision.DENIED: ReviewDecision.Denied,
            ApprovalDecision.PENDING: ReviewDecision.TimedOut,
        }[self]


# ══════════════════════════════════════════════════════════════════════════════
# Errors — port of codex_protocol::error::CodexErr classification used by the
# turn loop's retry/error paths (session/turn.rs run_turn match arms).
# ══════════════════════════════════════════════════════════════════════════════

class CodexError(Exception):
    """Base error of the codex workflow loop with retry classification."""

    kind = "codex_error"

    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.message = message
        self.retryable = retryable

    def is_retryable(self) -> bool:
        return self.retryable

    def __str__(self) -> str:
        return self.message


class TurnAbortedError(CodexError):
    """Turn was aborted (user interrupt / budget) — run_turn propagates it."""
    kind = "turn_aborted"

    def __init__(self, reason: TurnAbortReason = TurnAbortReason.Interrupted,
                 message: str = "turn aborted"):
        super().__init__(message, retryable=False)
        self.reason = reason


class ContextWindowExceededError(CodexError):
    kind = "context_window_exceeded"

    def __init__(self, message: str = "context window exceeded"):
        super().__init__(message, retryable=False)


class UsageLimitReachedError(CodexError):
    kind = "usage_limit_reached"

    def __init__(self, message: str = "usage limit reached",
                 rate_limits: Optional[dict] = None):
        super().__init__(message, retryable=False)
        self.rate_limits = rate_limits


class ResponseStreamError(CodexError):
    """Stream failed before response.completed — retryable (Rust: stream closed)."""
    kind = "response_stream"

    def __init__(self, message: str = "response stream error"):
        super().__init__(message, retryable=True)


class InvalidImageRequestError(CodexError):
    """Invalid image detected — sanitize tool output and re-sample."""
    kind = "invalid_image_request"

    def __init__(self, message: str = "invalid image request"):
        super().__init__(message, retryable=False)


class FatalError(CodexError):
    kind = "fatal"

    def __init__(self, message: str):
        super().__init__(message, retryable=False)


# ══════════════════════════════════════════════════════════════════════════════
# CancellationToken — port of tokio_util::sync::CancellationToken (child tokens)
# ══════════════════════════════════════════════════════════════════════════════

class CancellationToken:
    """Cooperative cancellation token with child-token support."""

    def __init__(self, parent: Optional["CancellationToken"] = None):
        self._flag = threading.Event()
        self._parent = parent

    def cancel(self) -> None:
        self._flag.set()
        if self._parent is not None:
            self._parent.cancel()

    @property
    def is_cancelled(self) -> bool:
        return self._flag.is_set() or (
            self._parent is not None and self._parent.is_cancelled)

    def child_token(self) -> "CancellationToken":
        return CancellationToken(parent=self)

    def throw_if_cancelled(self, reason: TurnAbortReason =
                           TurnAbortReason.Interrupted) -> None:
        """Raise TurnAbortedError if cancelled — used at loop yield points."""
        if self.is_cancelled:
            raise TurnAbortedError(reason)


# ══════════════════════════════════════════════════════════════════════════════
# EventMsg — port of codex_protocol::protocol::EventMsg (subset used by the loop)
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class TurnStartedEvent:
    turn_id: str = ""
    started_at: Optional[str] = None


@dataclass
class TurnCompleteEvent:
    turn_id: str = ""
    last_agent_message: Optional[str] = None


@dataclass
class TurnAbortedEvent:
    turn_id: str = ""
    reason: TurnAbortReason = TurnAbortReason.Interrupted
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    duration_ms: Optional[int] = None


@dataclass
class ErrorEvent:
    message: str = ""


@dataclass
class WarningEvent:
    message: str = ""


@dataclass
class ContextCompactedEvent:
    reason: str = "manual"          # CompactionReason value
    phase: str = "mid_turn"         # CompactionPhase value
    message: str = ""


@dataclass
class TokenCountEvent:
    turn_id: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


@dataclass
class ItemStartedEvent:
    item_id: str = ""
    item_type: str = ""             # message | reasoning | agent_message | tool_call ...


@dataclass
class ItemCompletedEvent:
    item_id: str = ""
    item_type: str = ""


@dataclass
class AskForApprovalEvent:
    call_id: str = ""
    tool_name: str = ""
    tool_args: dict = field(default_factory=dict)
    reason: Optional[str] = None


@dataclass
class TurnDiffEvent:
    files: list = field(default_factory=list)   # [{path, kind, diff, truncated}]
    turn_id: str = ""


EventMsg = (TurnStartedEvent | TurnCompleteEvent | TurnAbortedEvent | ErrorEvent
            | WarningEvent | ContextCompactedEvent | TokenCountEvent
            | ItemStartedEvent | ItemCompletedEvent | AskForApprovalEvent
            | TurnDiffEvent)


# ══════════════════════════════════════════════════════════════════════════════
# Status derivation — port of codex-rs/core/src/agent/status.rs
# ══════════════════════════════════════════════════════════════════════════════

def agent_status_from_event(msg: EventMsg) -> Optional[AgentStatus]:
    """Derive the next agent status from a single emitted event.

    Returns None when the event does not affect status tracking
    (exact port of agent_status_from_event).
    """
    if isinstance(msg, TurnStartedEvent):
        return AgentStatus.Running
    if isinstance(msg, TurnCompleteEvent):
        return AgentStatus.Completed(msg.last_agent_message)
    if isinstance(msg, TurnAbortedEvent):
        if msg.reason in (TurnAbortReason.Interrupted,
                          TurnAbortReason.BudgetLimited):
            return AgentStatus.Interrupted
        return AgentStatus.Errored(f"{msg.reason.value}")
    if isinstance(msg, ErrorEvent):
        return AgentStatus.Errored(msg.message)
    return None


def is_final(status: Any) -> bool:
    """Port of agent/status.rs is_final."""
    kind = status.kind if isinstance(status, _StatusPayload) else status
    return kind not in (AgentStatus.PendingInit, AgentStatus.Running,
                        AgentStatus.Interrupted)


# ══════════════════════════════════════════════════════════════════════════════
# ToolCallEvent — the UI-facing stream event (engine adapter output)
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ToolCallEvent:
    """Stream event yielded by the engine to the UI.

    Type strings are the stable UI contract: start, text, thinking,
    tool_call, tool_result, done, error, compaction, usage, approval,
    reminder, turn_diff, aborted, item_completed.
    """
    type: str
    tool: Optional[str] = None
    args: Optional[dict] = None
    content: Optional[str] = None
    rounds: Optional[int] = None
    usage: Optional[dict] = None
    timestamp: Optional[str] = None
    error: Optional[str] = None
    decision: Optional[Any] = None        # ApprovalDecision / ReviewDecision
    # Port extensions (ignored by older UIs):
    call_id: Optional[str] = None
    phase: Optional[str] = None           # compaction phase / lifecycle tag
    files: Optional[list] = None          # turn_diff payload
    status: Optional[str] = None          # agent status label

    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> dict:
        """JSON-safe serialization (used by the IPP executor)."""
        d = {
            "type": self.type,
            "timestamp": self.timestamp,
        }
        if self.tool is not None:
            d["tool"] = self.tool
        if self.args is not None:
            d["args"] = self.args
        if self.content is not None:
            d["content"] = self.content
        if self.rounds is not None:
            d["rounds"] = self.rounds
        if self.usage is not None:
            d["usage"] = self.usage
        if self.error is not None:
            d["error"] = self.error
        if self.decision is not None:
            d["decision"] = (self.decision.value
                             if isinstance(self.decision, enum.Enum)
                             else str(self.decision))
        if self.call_id is not None:
            d["call_id"] = self.call_id
        if self.phase is not None:
            d["phase"] = self.phase
        if self.files is not None:
            d["files"] = self.files
        if self.status is not None:
            d["status"] = self.status
        return d


def new_event_id() -> str:
    return str(uuid.uuid4())[:12]
