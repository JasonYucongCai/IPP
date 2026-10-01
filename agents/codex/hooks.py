# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/codex/hooks.py — Hook pipeline (Python port of Rust)

Faithful port of the hook pipeline in codex-rs/core/src/hook_runtime.rs
and session/turn.rs:

  • run_pending_session_start_hooks — SessionStart hooks may block the turn
  • run_hooks_and_record_inputs    — UserInputSubmitted hooks; user input
    is recorded into history only after hooks run
  • run_turn_stop_hooks            — Stop hooks can BLOCK turn completion
    with a continuation prompt (the turn loop re-samples on that prompt)
    or stop the turn; a stop hook that blocks without a prompt is
    downgraded to a warning (Rust: "Stop hook requested continuation
    without a prompt; ignoring the block.")

Hooks default to unregistered — the loop passes through untouched.
"""

from __future__ import annotations

import enum
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

logger = logging.getLogger("codex.hooks")


class HookEvent(enum.Enum):
    SessionStart = "session_start"
    UserInputSubmitted = "user_input_submitted"
    Stop = "stop"
    PreToolUse = "pre_tool_use"
    PostToolUse = "post_tool_use"
    Notification = "notification"


@dataclass
class HookContext:
    """Context passed to hook callables (port-lite of HookContext)."""
    session: Any = None
    turn: Any = None
    tool_name: str = ""
    tool_args: dict = field(default_factory=dict)
    input_text: str = ""
    last_agent_message: Optional[str] = None

    def add_prompt_message(self, content: str) -> None:
        """Continuation fragment a Stop hook can contribute."""
        self._continuations = getattr(self, "_continuations", []) + [content]
        setattr(self, "_continuations", self._continuations)


@dataclass
class HookOutcome:
    """Aggregated result of one hook pipeline run."""
    should_stop: bool = False
    should_block: bool = False
    continuation_fragments: list = field(default_factory=list)

    def merge(self, other: "HookOutcome") -> "HookOutcome":
        self.should_stop = self.should_stop or other.should_stop
        self.should_block = self.should_block or other.should_block
        self.continuation_fragments.extend(other.continuation_fragments)
        return self


HookFn = Callable[[HookEvent, HookContext], Optional[HookOutcome]]


class HookManager:
    """Registry of hook callables per event type."""

    def __init__(self):
        self._hooks: dict[HookEvent, list] = {}

    def register(self, event: HookEvent, fn: HookFn) -> None:
        self._hooks.setdefault(event, []).append(fn)

    def clear(self) -> None:
        self._hooks.clear()

    def run(self, event: HookEvent, ctx: HookContext) -> HookOutcome:
        outcome = HookOutcome()
        for fn in self._hooks.get(event, ()):
            try:
                result = fn(event, ctx) or HookOutcome()
                outcome.merge(result)
            except Exception as e:  # hooks must not wedge the turn
                logger.exception("hook failed for %s", event.value)
        return outcome


# ══════════════════════════════════════════════════════════════════════════════
# Turn-level hook helpers — port of session/turn.rs
# ══════════════════════════════════════════════════════════════════════════════

def run_pending_session_start_hooks(session: Any, turn: Any) -> bool:
    """Run SessionStart hooks. Returns True when the turn must not proceed."""
    hooks: Optional[HookManager] = getattr(session, "hooks", None)
    if hooks is None:
        return False
    ctx = HookContext(session=session, turn=turn)
    return hooks.run(HookEvent.SessionStart, ctx).should_stop


def run_hooks_and_record_inputs(session: Any, turn: Any,
                                inputs: list) -> bool:
    """Run UserInputSubmitted hooks, then record inputs into history.

    Returns True when a hook requested the turn to stop.
    Port of run_hooks_and_record_inputs in session/turn.rs.
    """
    if not inputs:
        return False
    hooks: Optional[HookManager] = getattr(session, "hooks", None)
    for item in inputs:
        text = str(item.get("content", "")) if isinstance(item, dict) else str(item)
        if hooks is not None:
            ctx = HookContext(session=session, turn=turn, input_text=text)
            if hooks.run(HookEvent.UserInputSubmitted, ctx).should_stop:
                return True
        session.record_input(item)
    return False


def run_turn_stop_hooks(session: Any, turn: Any,
                        already_active: bool,
                        last_agent_message: Optional[str]) -> HookOutcome:
    """Run Stop hooks when the model is done (port of run_turn_stop_hooks)."""
    hooks: Optional[HookManager] = getattr(session, "hooks", None)
    if hooks is None:
        return HookOutcome()
    ctx = HookContext(session=session, turn=turn,
                      last_agent_message=last_agent_message)
    outcome = hooks.run(HookEvent.Stop, ctx)
    if outcome.should_block and not outcome.continuation_fragments:
        logger.warning(
            "Stop hook requested continuation without a prompt; "
            "ignoring the block.")
        outcome.should_block = False
    return outcome
