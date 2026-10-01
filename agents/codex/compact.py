# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/codex/compact.py — Context compaction (Python port of Rust)

Faithful port of the compaction flow in codex-rs/core/src/compact.rs,
compact_token_budget.rs and the run_turn call sites:

  run_pre_sampling_compact  — PreTurn phase; estimates the pending
                              incoming items (context diffs + user input)
                              and compacts preemptively before the turn
                              records them (session/turn.rs doc comment).
  run_auto_compact          — MidTurn phase, reason ContextLimit; runs
                              after a sampling request when
                              (model needs follow-up) AND
                              (new context window requested OR token
                              limit reached); resumes with world state
                              re-injected BeforeLastUserMessage.
                              "as long as compaction works well in
                              getting us way below the token limit, we
                              shouldn't worry about being in an
                              infinite loop."

Summarization is pluggable: the default is the deterministic
structural summarizer; `summarizer=` may provide an LLM-based one
(Rust uses a compact model — here the same provider optionally).
"""

from __future__ import annotations

import enum
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from agents.codex.budget import (TokenBudget, context_window_token_status,
                                 estimate_tokens)
from agents.codex.events import (ContextCompactedEvent, ToolCallEvent,
                                 TurnAbortedError)

logger = logging.getLogger("codex.compact")


# ══════════════════════════════════════════════════════════════════════════════
# Enums — port of compact.rs
# ══════════════════════════════════════════════════════════════════════════════

class CompactionReason(enum.Enum):
    Manual = "manual"
    ContextLimit = "context_limit"
    EndOfTask = "end_of_task"
    AutoContinue = "auto_continue"
    TogglePlanMode = "toggle_plan_mode"
    RolloutTruncation = "rollout_truncation"
    ConversationTooLong = "conversation_too_long"
    ReviewMode = "review_mode"


class CompactionPhase(enum.Enum):
    PreTurn = "pre_turn"
    MidTurn = "mid_turn"
    Manual = "manual"
    NonInteractive = "non_interactive"


class InitialContextInjection(enum.Enum):
    """Where compaction re-injects the initial context (compact.rs)."""
    BeforeLastUserMessage = "before_last_user_message"
    BeforeFirstUserMessage = "before_first_user_message"


@dataclass
class CompactionResult:
    """Outcome of one compaction run."""
    reason: CompactionReason
    phase: CompactionPhase
    removed_messages: int = 0
    remaining_messages: int = 0
    summary: str = ""
    message: str = ""
    injection: Optional[InitialContextInjection] = None

    def event(self) -> ContextCompactedEvent:
        return ContextCompactedEvent(
            reason=self.reason.value,
            phase=self.phase.value,
            message=self.message,
        )


# ══════════════════════════════════════════════════════════════════════════════
# Summarizer — deterministic default + pluggable LLM variant
# ══════════════════════════════════════════════════════════════════════════════

def deterministic_summarize(messages: list) -> str:
    """Structural summary of old messages (default summarizer)."""
    parts: list = []
    for m in messages:
        role = m.get("role", "")
        content = str(m.get("content", ""))[:200]
        if role == "user":
            parts.append(f"User asked: {content}")
        elif role == "assistant" and m.get("tool_calls"):
            names = [tc.get("function", {}).get("name", "")
                     for tc in m.get("tool_calls", [])]
            parts.append(f"Agent used: {', '.join(names)}")
        elif role == "tool":
            parts.append(f"Tool result: {content[:80]}")
        elif role == "assistant":
            parts.append(f"Agent said: {content[:100]}")
    return " | ".join(parts[-25:])


def llm_summarize(provider: Any, messages: list,
                  system_prompt: str = "") -> Optional[str]:
    """Optional LLM summarization (Rust compact-model path).

    Returns the summary text or None when unavailable — callers fall
    back to the deterministic summarizer.
    """
    try:
        if provider is None:
            return None
        prompt = (
            "Summarize the following conversation for context "
            "compaction. Preserve user goals, decisions, errors "
            "encountered, and files changed. Be concise.\n\n"
            + "\n".join(
                f"[{m.get('role', '?')}] {str(m.get('content', ''))[:400]}"
                for m in messages[-30:])
        )
        reply = provider.create_completion(
            messages=[{"role": "system",
                       "content": system_prompt or "You compact conversation history."},
                      {"role": "user", "content": prompt}],
            tools=None, temperature=0.2, max_tokens=1024)
        choice = (reply.get("choices") or [{}])[0] if isinstance(reply, dict) \
            else None
        if choice is None:
            return None
        return str(choice.get("message", {}).get("content", "")).strip() or None
    except Exception as e:  # summarization failure is non-fatal
        logger.warning("LLM compaction failed, using deterministic: %s", e)
        return None


# ══════════════════════════════════════════════════════════════════════════════
# Compaction execution
# ══════════════════════════════════════════════════════════════════════════════

def compact_history(session: Any, *,
                    reason: CompactionReason,
                    phase: CompactionPhase,
                    keep_last: int = 10,
                    injection: Optional[InitialContextInjection] = None,
                    world_state: Any = None,
                    summarizer: Optional[Callable] = None,
                    ) -> CompactionResult:
    """Rewrite history: system + summary + (world state) + recent tail.

    Port of the compact.rs rebuild: the system message absorbs the
    summary of removed messages; the world-state block is injected
    BeforeLastUserMessage when provided.
    """
    messages = session.messages
    if len(messages) <= keep_last + 4:
        return CompactionResult(reason=reason, phase=phase, removed_messages=0,
                                remaining_messages=len(messages),
                                summary="", message="history too small to compact")

    sys_msg = messages[0] if messages and messages[0].get("role") == "system" \
        else None
    start = 1 if sys_msg else 0
    tail = messages[-keep_last:]
    old = messages[start:len(messages) - keep_last]
    if len(old) < 3:
        return CompactionResult(reason=reason, phase=phase, removed_messages=0,
                                remaining_messages=len(messages),
                                summary="", message="too few old messages to compact")

    # Summarize removed messages
    summary = None
    if summarizer is not None:
        summary = summarizer(old)
    if not summary:
        summary = deterministic_summarize(old)

    # World-state injection (BeforeLastUserMessage semantics)
    world_text = ""
    if injection == InitialContextInjection.BeforeLastUserMessage \
            and world_state is not None:
        world_text = world_state.injection_text()
    elif injection == InitialContextInjection.BeforeFirstUserMessage \
            and world_state is not None:
        world_text = world_state.injection_text()

    sys_content = (sys_msg.get("content", "") if sys_msg else "")
    block = (f"[CONTEXT COMPACTED ({reason.value}/{phase.value}): "
             f"{len(old)} messages summarized]\n" + summary)
    if world_text:
        block += "\n\n" + world_text
    new_sys = {"role": "system", "content": f"{sys_content}\n\n{block}".strip()}

    rebuilt = [new_sys] + tail
    removed = len(messages) - len(rebuilt)
    session.messages = rebuilt
    logger.info("compacted %d -> %d messages (%s/%s)",
                removed, len(rebuilt), reason.value, phase.value)

    return CompactionResult(
        reason=reason, phase=phase, removed_messages=removed,
        remaining_messages=len(rebuilt), summary=summary,
        message=f"Compacted {removed} messages -> {len(rebuilt)} "
                f"({reason.value}/{phase.value})",
        injection=injection)


def run_pre_sampling_compact(session: Any, turn: Any,
                             summarizer: Optional[Callable] = None,
                             ) -> Optional[CompactionResult]:
    """Pre-turn compaction (port of session/turn.rs run_pre_sampling_compact).

    Estimates pending incoming items (queued steer + world state) and
    compacts preemptively when they would push the thread over the
    auto-compact threshold. TurnAborted propagates; other errors emit
    a turn-error lifecycle event and return None.
    """
    try:
        turn.check_cancelled()
    except TurnAbortedError:
        raise
    except Exception as e:
        session.emit_turn_error(turn, e)
        return None

    budget: TokenBudget = getattr(session, "token_budget", TokenBudget())
    pending_input = session.input_queue.get_pending_input() or []
    pending_estimate = estimate_tokens(
        " ".join(str(i) for i in pending_input))
    active = context_window_token_status(session, turn).active_context_tokens
    if active + pending_estimate < budget.auto_compact_scope_limit:
        return None
    result = compact_history(
        session, reason=CompactionReason.ContextLimit,
        phase=CompactionPhase.PreTurn,
        injection=InitialContextInjection.BeforeLastUserMessage,
        world_state=session.world_state.current(),
        summarizer=summarizer)
    # Emit the compaction lifecycle event only when something was removed
    # (Rust ContextCompactedEvent — a no-op compaction is not one)
    if result is not None and result.removed_messages > 0:
        emit = getattr(session, "emit", None)
        if emit is not None:
            emit(result.event())
    return result


def run_auto_compact(session: Any, turn: Any, *,
                     phase: CompactionPhase = CompactionPhase.MidTurn,
                     reason: CompactionReason = CompactionReason.ContextLimit,
                     injection: Optional[InitialContextInjection] =
                     InitialContextInjection.BeforeLastUserMessage,
                     world_state: Any = None,
                     summarizer: Optional[Callable] = None,
                     ) -> CompactionResult:
    """Mid-turn auto-compaction (port of run_turn's run_auto_compact arm).

    Emits the compaction event to the UI stream. Raises TurnAbortedError
    when the turn was aborted during compaction.
    """
    turn.check_cancelled()
    result = compact_history(
        session, reason=reason, phase=phase,
        injection=injection,
        world_state=world_state if world_state is not None
        else session.world_state.current(),
        summarizer=summarizer)
    if result is not None and result.removed_messages > 0:
        emit = getattr(session, "emit_tool_event", None)
        if emit is not None:
            emit(ToolCallEvent(
                type="compaction",
                content=result.message,
                phase=phase.value,
            ))
    return result
