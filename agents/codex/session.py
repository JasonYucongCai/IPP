# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/codex/session.py — Session orchestrator (Python port of Rust)

Faithful port of codex-rs/core/src/session/session.rs + codex_thread.rs
responsibilities:

  • Owns the conversation history (model-visible transcript)
  • Owns the InputQueue (steering while the model runs), the session-
    scoped ApprovalStore, the HookManager, the TurnDiffTracker and the
    WorldStateTracker
  • Owns the control surface: submit (new turn), steer (pending input),
    abort (cancellation → TurnAborted), status (AgentStatus derived
    from emitted events — agent/status.rs)
  • Emits EventMsg into the UI stream; the workflow control loop
    (turn.py run_turn) is driven from here
"""

from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from agents.codex.approvals import ApprovalStore
from agents.codex.budget import TokenBudget, estimate_history_tokens
from agents.codex.context import TurnContext
from agents.codex.diff_tracker import TurnDiffTracker, turn_diff_display_roots
from agents.codex.events import (AgentStatus, AskForApprovalEvent,
                                 ContextCompactedEvent, ErrorEvent, EventMsg,
                                 TokenCountEvent, ToolCallEvent,
                                 TurnAbortReason, TurnAbortedEvent,
                                 TurnCompleteEvent, TurnDiffEvent,
                                 TurnStartedEvent, WarningEvent,
                                 agent_status_from_event, is_final)
from agents.codex.hooks import HookManager
from agents.codex.input_queue import InputQueue
from agents.codex.world_state import WorldStateTracker

logger = logging.getLogger("codex.session")


@dataclass
class SessionConfig:
    """Per-session configuration snapshot (Rust ThreadConfigSnapshot-lite)."""
    model: str = ""
    approval_policy: Any = None          # policy.AskForApproval
    permission_profile: Any = None       # policy.PermissionProfile
    reasoning_effort: Optional[str] = None
    collaboration_mode: Any = None
    workspace_root: str = ""
    ephemeral: bool = False
    parallel_tool_calls: bool = False


class Session:
    """One codex thread's session state + control surface."""

    def __init__(self,
                 thread_id: str = "",
                 provider: Any = None,
                 config: Optional[SessionConfig] = None,
                 system_prompt: str = "",
                 approval_handler: Optional[Callable] = None,
                 max_tool_rounds: int = 15,
                 ):
        self.thread_id = thread_id or str(uuid.uuid4())[:12]
        self.provider = provider
        self.config = config or SessionConfig()
        self.system_prompt = system_prompt
        self.approval_handler = approval_handler
        self.max_tool_rounds = max_tool_rounds

        # Sampling settings (used by turn.try_run_sampling_request)
        self.temperature = 0.3
        self.max_tokens = 8_192
        self.time_reminders = True
        self._mcp_tools: list = []

        # Model-visible transcript
        self.messages: list[dict] = []

        # Control state
        self.input_queue = InputQueue()
        self.approvals = ApprovalStore()
        self.hooks = HookManager()
        self.diff_tracker: Optional[TurnDiffTracker] = None
        self.world_state = WorldStateTracker()
        self.token_budget = TokenBudget()
        self.rate_limits: dict = {}

        # Active turn
        self.turn: Optional[TurnContext] = None
        self._status: AgentStatus = AgentStatus.PendingInit
        self._status_lock = threading.Lock()
        self._new_context_window_request = False
        self._abort_reasons: dict[str, TurnAbortReason] = {}

        # Session counters
        self._session_tokens = 0
        self._rounds_run = 0

        # Event sink (UI stream adapter)
        self._emit_hook: Optional[Callable[[ToolCallEvent], None]] = None

    @property
    def approval_policy(self) -> Any:
        """Active approval policy (from config; parsed by policy.py)."""
        from agents.codex.policy import parse_approval_policy
        return parse_approval_policy(self.config.approval_policy)

    # ══════════════════════════════════════════════════════════════════════
    # Turn support helpers (used by turn.py)
    # ══════════════════════════════════════════════════════════════════════

    def _display_roots_for_turn(self, turn: TurnContext) -> list:
        """Diff-review roots: turn cwd + workspace root (Rust display roots)."""
        roots = turn_diff_display_roots(turn.cwd)
        ws = getattr(self.config, "workspace_root", "")
        if ws and ws not in roots:
            roots.append(ws)
        return roots

    def _make_diff_tracker(self, display_roots: list) -> TurnDiffTracker:
        return TurnDiffTracker(display_roots=display_roots)

    # ══════════════════════════════════════════════════════════════════════
    # Event emission — status is derived from emitted events (status.rs)
    # ══════════════════════════════════════════════════════════════════════

    def set_event_sink(self, fn: Optional[Callable[[ToolCallEvent], None]]):
        self._emit_hook = fn

    def emit(self, event: EventMsg) -> None:
        """Emit a protocol event: update status + forward to the sink."""
        status = agent_status_from_event(event)
        if status is not None:
            with self._status_lock:
                self._status = status
        if self._emit_hook is None:
            return
        mapped = _event_to_tool_event(event)
        if mapped is not None:
            self._emit_hook(mapped)

    def emit_tool_event(self, event: ToolCallEvent) -> None:
        if self._emit_hook is not None:
            self._emit_hook(event)

    def emit_turn_error(self, turn: TurnContext, error: Exception) -> None:
        """Turn error lifecycle: status + UI error event."""
        self.emit(ErrorEvent(message=str(error)))

    # ══════════════════════════════════════════════════════════════════════
    # Status (port of agent/status.rs usage)
    # ══════════════════════════════════════════════════════════════════════

    @property
    def status(self) -> AgentStatus:
        with self._status_lock:
            return self._status

    @property
    def status_is_final(self) -> bool:
        return is_final(self.status)

    # ══════════════════════════════════════════════════════════════════════
    # Control surface (codex_thread.rs)
    # ══════════════════════════════════════════════════════════════════════

    def submit(self, content: str, *, turn_id: str = "") -> None:
        """Queue a user submission (Rust submit) — steers the active turn
        or buffers as pending input for the next one."""
        self.input_queue.submit_user_message(content)

    def steer(self, content: str) -> None:
        """Steer the running turn — drained between sampling requests."""
        self.input_queue.submit_user_message(content)

    def abort(self, reason: TurnAbortReason = TurnAbortReason.Interrupted,
              message: str = "turn aborted") -> None:
        """Interrupt the active turn (Rust abort / cancel)."""
        turn = self.turn
        if turn is not None:
            turn.aborted = True
            turn.cancellation.cancel()
        self._abort_reasons[self.thread_id] = reason
        logger.info("abort requested: %s (%s)", reason.value, message)

    def is_aborted(self) -> bool:
        return bool(self.turn and self.turn.cancellation.is_cancelled)

    # ── context-window request (run_turn's take_new_context_window_request) ──

    def set_new_context_window_request(self) -> None:
        self._new_context_window_request = True

    def take_new_context_window_request(self) -> bool:
        value = self._new_context_window_request
        self._new_context_window_request = False
        return value

    # ══════════════════════════════════════════════════════════════════════
    # History (session.rs)
    # ══════════════════════════════════════════════════════════════════════

    def record_input(self, item: Any) -> None:
        """Record a user/tool item into the model-visible transcript."""
        if isinstance(item, dict):
            self.messages.append(item)
        else:
            self.messages.append({"role": "user", "content": str(item)})

    def record_assistant_tool_calls(self, content: str,
                                    tool_calls: list) -> None:
        self.messages.append({
            "role": "assistant",
            "content": content or "",
            "tool_calls": tool_calls,
        })

    def record_assistant_message(self, content: str) -> None:
        if content:
            self.messages.append({"role": "assistant", "content": content})

    def record_tool_output(self, call_id: str, content: str) -> None:
        self.messages.append({
            "role": "tool",
            "tool_call_id": call_id,
            "content": content,
        })

    def replace_last_turn_images(self, placeholder: str) -> bool:
        """Invalid-image sanitization (Rust: replace_last_turn_images)."""
        for i in range(len(self.messages) - 1, -1, -1):
            msg = self.messages[i]
            if msg.get("role") == "user":
                content = msg.get("content")
                if isinstance(content, list):
                    msg["content"] = placeholder
                    return True
                break
        return False

    def clone_history_for_prompt(self) -> list:
        """The model-visible input for one sampling request (Rust for_prompt)."""
        return [dict(m) for m in self.messages]

    def get_estimated_token_count(self, turn: Optional[TurnContext] = None) -> int:
        return estimate_history_tokens(self.messages)

    def get_base_instructions(self) -> str:
        return self.system_prompt or ""

    # ══════════════════════════════════════════════════════════════════════
    # Counters
    # ══════════════════════════════════════════════════════════════════════

    def add_tokens(self, total: int) -> None:
        self._session_tokens += total
        if self.turn is not None:
            self.turn.tokens_used += total

    @property
    def total_tokens_used(self) -> int:
        return self._session_tokens

    def note_round(self) -> None:
        self._rounds_run += 1

    # ══════════════════════════════════════════════════════════════════════
    # Reset
    # ══════════════════════════════════════════════════════════════════════

    def reset(self) -> None:
        self.messages.clear()
        self.approvals.clear()
        self.input_queue.clear_pending()
        self._session_tokens = 0
        self._rounds_run = 0
        self._status = AgentStatus.PendingInit
        self.turn = None
        self.diff_tracker = None
        self.world_state = WorldStateTracker()


# ══════════════════════════════════════════════════════════════════════════════
# Event mapping — protocol EventMsg → UI ToolCallEvent
# ══════════════════════════════════════════════════════════════════════════════

def _event_to_tool_event(event: EventMsg) -> Optional[ToolCallEvent]:
    if isinstance(event, TurnStartedEvent):
        return ToolCallEvent(type="start", content=f"Turn {event.turn_id} started",
                             status="running")
    if isinstance(event, TurnCompleteEvent):
        return ToolCallEvent(type="done", content=event.last_agent_message,
                             status="completed")
    if isinstance(event, TurnAbortedEvent):
        return ToolCallEvent(type="aborted", error=event.reason.value,
                             status="interrupted")
    if isinstance(event, ErrorEvent):
        return ToolCallEvent(type="error", error=event.message,
                             status="errored")
    if isinstance(event, ContextCompactedEvent):
        return ToolCallEvent(type="compaction", content=event.message,
                             phase=event.phase)
    if isinstance(event, TokenCountEvent):
        return ToolCallEvent(type="usage", usage={
            "in": event.prompt_tokens, "out": event.completion_tokens,
            "total": event.total_tokens})
    if isinstance(event, TurnDiffEvent):
        return ToolCallEvent(type="turn_diff", files=event.files)
    if isinstance(event, AskForApprovalEvent):
        return ToolCallEvent(type="approval", tool=event.tool_name,
                             call_id=event.call_id)
    if isinstance(event, WarningEvent):
        return ToolCallEvent(type="reminder", content=event.message)
    return None
