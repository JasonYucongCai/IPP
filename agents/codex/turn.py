# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/codex/turn.py — The workflow control loop (Python port of Rust)

Faithful port of codex-rs/core/src/session/turn.rs — the heart of the
Codex CLI:

  run_turn                    →  the outer turn loop (line-for-line
                                 port of run_turn): pre-sampling
                                 compaction, step context, world state,
                                 hooks, the drain-pending-input loop,
                                 auto-compaction, stop hooks, error
                                 arms (TurnAborted / invalid image /
                                 general)
  run_sampling_request        →  the retry loop around one sampling
                                 request (stream_max_retries, backoff,
                                 rate-limit updates)
  try_run_sampling_request    →  the streaming state machine: text
                                 deltas, tool calls (queued + executed
                                 in order, FuturesOrdered semantics
                                 optional), usage accounting, response
                                 completion

Key invariants carried over from the Rust loop:
  • Fresh turn input is sampled BEFORE pending steering is drained
    (`can_drain_pending_input = input.is_empty()`).
  • After sampling: `needs_follow_up = model_needs_follow_up ||
    has_pending_input`; auto-compaction runs only when
    `needs_follow_up && (new_context_window_request || token limit)`.
  • Stop hooks can block completion with a continuation prompt (the
    loop re-samples), or stop the turn.
  • The primary transcript is never mutated after a turn completes.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Generator, Optional

from agents.codex.budget import context_window_token_status, maybe_record
from agents.codex.compact import (CompactionPhase, CompactionReason,
                                  InitialContextInjection,
                                  run_auto_compact,
                                  run_pre_sampling_compact)
from agents.codex.context import StepContext, TurnContext
from agents.codex.events import (CodexError, ContextWindowExceededError,
                                 FatalError, InvalidImageRequestError,
                                 ResponseStreamError, TokenCountEvent,
                                 ToolCallEvent, TurnAbortedError,
                                 TurnCompleteEvent, TurnStartedEvent,
                                 UsageLimitReachedError)
from agents.codex.hooks import (run_hooks_and_record_inputs,
                                run_pending_session_start_hooks,
                                run_turn_stop_hooks)
from agents.codex.router import (FunctionCallError, ToolCall, ToolRouter)

logger = logging.getLogger("codex.turn")


# ══════════════════════════════════════════════════════════════════════════════
# Result types
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class SamplingRequestResult:
    """Port of session/turn.rs SamplingRequestResult."""
    needs_follow_up: bool = False
    last_agent_message: Optional[str] = None


@dataclass
class Prompt:
    """One sampling request view (Rust Prompt)."""
    input: list                       # model-visible messages
    tool_definitions: list            # advertised tools
    system_prompt: str = ""


# ══════════════════════════════════════════════════════════════════════════════
# run_turn — port of session/turn.rs run_turn
# ══════════════════════════════════════════════════════════════════════════════

def run_turn(session: Any,
             turn: TurnContext,
             input_items: list,
             emit: Callable[[ToolCallEvent], None],
             summarizer: Optional[Callable] = None,
             ) -> Optional[str]:
    """Run one full turn. Returns the last agent message (Rust run_turn).

    Raises TurnAbortedError when the turn was interrupted (the caller
    emits the TurnAborted lifecycle event and updates status).
    """
    session.emit(TurnStartedEvent(turn_id=turn.turn_id))

    # ── Pre-turn compaction (before context updates + user message) ──────
    try:
        run_pre_sampling_compact(session, turn, summarizer=summarizer)
    except TurnAbortedError:
        raise
    except Exception as e:
        session.emit_turn_error(turn, e)
        logger.error("Failed to run pre-sampling compact: %s", e)
        return None

    # ── Step context + world state (the turn owns the first step) ────────
    first_step = _capture_step(session, turn)
    world_state = session.world_state.record_context_updates_and_set_reference_context_item(
        session, turn)
    display_roots = session._display_roots_for_turn(turn)
    session.diff_tracker = session._make_diff_tracker(display_roots)

    # Skills/plugins injection: the Python toolset is flat (tools.codex);
    # no separate skills crate to inject. (Documented port boundary.)

    if run_pending_session_start_hooks(session, turn):
        return None

    can_drain_pending_input = not input_items
    if run_hooks_and_record_inputs(session, turn, input_items):
        return None

    # ── Main loop (Rust run_turn loop) ───────────────────────────────────
    last_agent_message: Optional[str] = None
    stop_hook_active = False
    next_step = first_step
    rounds = 0
    completed = False

    while True:
        # Pending input = steering the user submitted while the model ran.
        pending_input = (session.input_queue.get_pending_input()
                         if can_drain_pending_input else [])

        if run_hooks_and_record_inputs(session, turn, pending_input):
            completed = True
            break

        _maybe_time_reminder(session, turn, emit)

        # One request view: context, advertised tools, tool calls.
        step = next_step or _capture_step(session, turn)
        next_step = None

        # DeferredExecutor: re-record world state only when changed.
        if turn.features.enabled(turn.features.DeferredExecutor):
            world_state = session.world_state.record_step_world_state_if_changed(
                world_state, session, turn)

        sampling_input = session.clone_history_for_prompt()

        sampling_result: Optional[SamplingRequestResult] = None
        try:
            sampling_result, _used_input = run_sampling_request(
                session, turn, step, emit)
        except TurnAbortedError:
            raise
        except InvalidImageRequestError as img_err:
            if session.replace_last_turn_images("Invalid image"):
                logger.warning(
                    "Invalid image detected; sanitizing tool output "
                    "to prevent poisoning")
                continue
            session.emit_turn_error(turn, img_err)
            break
        except ContextWindowExceededError as ctx_err:
            session.emit_turn_error(turn, ctx_err)
            break
        except UsageLimitReachedError as usage_err:
            if usage_err.rate_limits:
                session.rate_limits.update(usage_err.rate_limits)
            session.emit_turn_error(turn, usage_err)
            break
        except CodexError as codex_err:
            logger.info("Turn error: %s", codex_err)
            session.emit_turn_error(turn, codex_err)
            break
        except Exception as e:  # defensive: provider faults must not kill UI
            logger.exception("unexpected turn error")
            session.emit_turn_error(turn, e)
            break

        can_drain_pending_input = True
        rounds += 1

        has_pending_input = session.input_queue.has_pending_input()
        token_status = context_window_token_status(session, turn)
        estimated_token_count = session.get_estimated_token_count(turn)

        needs_follow_up = (sampling_result.needs_follow_up
                           or has_pending_input)
        token_limit_reached = token_status.token_limit_reached

        logger.debug(
            "post sampling: turn=%s total=%d est=%d limit_reached=%s "
            "needs_follow_up=%s has_pending=%s",
            turn.turn_id, token_status.active_context_tokens,
            estimated_token_count, token_limit_reached,
            sampling_result.needs_follow_up, has_pending_input)

        maybe_record(session, turn, token_status.tokens_until_compaction)

        # Auto-compact (Rust: "as long as compaction works well in
        # getting us way below the token limit, we shouldn't worry
        # about being in an infinite loop.")
        if needs_follow_up and (
                session.take_new_context_window_request()
                or token_limit_reached):
            try:
                run_auto_compact(
                    session, turn, phase=CompactionPhase.MidTurn,
                    reason=CompactionReason.ContextLimit,
                    injection=InitialContextInjection.BeforeLastUserMessage,
                    world_state=world_state,
                    summarizer=summarizer)
            except TurnAbortedError:
                raise
            except Exception as e:
                session.emit_turn_error(turn, e)
                return None
            can_drain_pending_input = not sampling_result.needs_follow_up
            continue

        if not needs_follow_up:
            last_agent_message = sampling_result.last_agent_message
            stop_outcome = run_turn_stop_hooks(
                session, turn, stop_hook_active, last_agent_message)
            if stop_outcome.should_block \
                    and stop_outcome.continuation_fragments:
                hook_prompt = "\n".join(
                    stop_outcome.continuation_fragments)
                session.record_input({"role": "user", "content": hook_prompt})
                emit(ToolCallEvent(
                    type="reminder",
                    content="Stop hook requested continuation — resuming",
                ))
                stop_hook_active = True
                continue
            if stop_outcome.should_stop:
                completed = True
                break
            completed = True
            break

        # Model needs follow-up but no compaction: loop again (new sampling).
        if rounds >= session.max_tool_rounds:
            emit(ToolCallEvent(
                type="error",
                error=(f"Maximum tool rounds ({session.max_tool_rounds}) "
                       "reached without completion"),
            ))
            break
        continue

    # ── Turn completion (success paths only — errors keep status Errored) ─
    if completed:
        session.emit(TurnCompleteEvent(
            turn_id=turn.turn_id, last_agent_message=last_agent_message))
    return last_agent_message


# ══════════════════════════════════════════════════════════════════════════════
# run_sampling_request — port of session/turn.rs run_sampling_request
# ══════════════════════════════════════════════════════════════════════════════

def run_sampling_request(session: Any, turn: TurnContext,
                         step: StepContext,
                         emit: Callable[[ToolCallEvent], None],
                         ) -> tuple:
    """One sampling request with the retry loop (Rust run_sampling_request).

    Returns (SamplingRequestResult, input_used).
    """
    router = ToolRouter.from_context(session, step)
    base_instructions = session.get_base_instructions()
    max_retries = turn.provider_stream_max_retries(default=2)
    retries = 0
    initial_input: Optional[list] = session.clone_history_for_prompt()
    original_input: Optional[list] = None

    while True:
        prompt = _build_prompt(
            initial_input or session.clone_history_for_prompt(),
            router, turn, base_instructions)
        initial_input = None

        try:
            output = try_run_sampling_request(
                session, turn, step, router, prompt, emit)
            return output, original_input or prompt.input
        except ContextWindowExceededError:
            raise
        except UsageLimitReachedError as e:
            if e.rate_limits:
                session.rate_limits.update(e.rate_limits)
            raise
        except CodexError as e:
            if original_input is None:
                original_input = prompt.input
            if not e.is_retryable():
                raise
            retries += 1
            if retries > max_retries:
                logger.warning("sampling retries exhausted (%d)", max_retries)
                raise
            turn.timing.record_sampling_retry()
            emit(ToolCallEvent(
                type="reminder",
                content=f"Retrying model request ({retries}/{max_retries})…",
            ))
            time.sleep(1.0 * retries)          # linear backoff
            turn.check_cancelled()


def _build_prompt(input_messages: list, router: ToolRouter,
                  turn: TurnContext, base_instructions: str) -> Prompt:
    """Assemble one sampling request view (Rust build_prompt)."""
    return Prompt(input=input_messages,
                  tool_definitions=router.tool_definitions(),
                  system_prompt=base_instructions)


# ══════════════════════════════════════════════════════════════════════════════
# try_run_sampling_request — port of the streaming state machine
# ══════════════════════════════════════════════════════════════════════════════

def try_run_sampling_request(session: Any, turn: TurnContext,
                             step: StepContext, router: ToolRouter,
                             prompt: Prompt,
                             emit: Callable[[ToolCallEvent], None],
                             ) -> SamplingRequestResult:
    """Stream one model response and execute its tool calls (Rust
    try_run_sampling_request)."""
    turn.timing.begin_sampling()

    provider = session.provider
    if provider is None:
        raise ResponseStreamError("no LLM provider attached to session")

    temperature = getattr(session, "temperature", 0.3)
    max_tokens = getattr(session, "max_tokens", 8192)

    stream = provider.create_completion_stream(
        messages=_with_system(prompt),
        tools=prompt.tool_definitions or None,
        temperature=temperature,
        max_tokens=max_tokens,
    )

    needs_follow_up = False
    last_agent_message: Optional[str] = None
    text_parts: list = []
    stream_usage = 0

    # ── receive loop (Rust `loop { stream.next() }`) ─────────────────────
    msg = None
    try:
        while True:
            try:
                kind, data = next(stream)
            except StopIteration as e:
                msg = e.value          # PEP 380: accumulated completion
                break
            turn.check_cancelled()

            if kind == "text":
                turn.timing.note_first_token()
                text_parts.append(str(data))
                emit(ToolCallEvent(type="text", content=str(data)))
            elif kind == "thinking":
                emit(ToolCallEvent(type="thinking", content=str(data)))
            elif kind == "usage":
                stream_usage = data
    except TurnAbortedError:
        raise
    except CodexError:
        raise
    except Exception as e:
        raise ResponseStreamError(
            f"model stream failed: {e}") from e

    if msg is None:
        raise ResponseStreamError("stream closed before response.completed")

    # ── account usage ────────────────────────────────────────────────────
    usage = getattr(msg, "usage", None) or getattr(msg, "_usage_total", None)
    total_tokens = 0
    if usage is not None:
        total_tokens = (getattr(usage, "total_tokens", 0)
                        or stream_usage or 0)
        session.add_tokens(total_tokens)
        session.emit(TokenCountEvent(
            turn_id=turn.turn_id,
            prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
            total_tokens=total_tokens))

    choice = msg.choices[0] if getattr(msg, "choices", None) else None
    if choice is None:
        raise ResponseStreamError("model returned an empty response")

    choice_msg = choice.message

    # ── tool calls? (Rust OutputItemDone → handle_output_item_done) ──────
    tool_calls = getattr(choice_msg, "tool_calls", None) or []
    if tool_calls:
        session.record_assistant_tool_calls(
            _content_text(choice_msg, text_parts),
            [_tc_history_dict(tc) for tc in tool_calls])
        _execute_tool_calls(session, turn, router, tool_calls, emit)
        needs_follow_up = True
        return SamplingRequestResult(needs_follow_up=True,
                                     last_agent_message=None)

    # ── final text response ─────────────────────────────────────────────
    reply = _content_text(choice_msg, text_parts)
    if not reply and text_parts:
        reply = "".join(text_parts)
    reply = reply.strip()
    session.record_assistant_message(reply)
    last_agent_message = reply or None
    return SamplingRequestResult(needs_follow_up=False,
                                 last_agent_message=last_agent_message)


def _with_system(prompt: Prompt) -> list:
    """Prepend the system prompt when the history lacks one."""
    messages = list(prompt.input)
    if prompt.system_prompt and (
            not messages or messages[0].get("role") != "system"):
        messages.insert(0, {"role": "system", "content": prompt.system_prompt})
    return messages


def _content_text(choice_msg: Any, text_parts: list) -> str:
    content = getattr(choice_msg, "content", "") or ""
    return str(content)


def _tc_history_dict(tc: Any) -> dict:
    """OpenAI-shaped tool call for the model-visible history."""
    fn = tc.function if hasattr(tc, "function") else {}
    return {
        "id": getattr(tc, "id", "") or str(time.time_ns()),
        "type": "function",
        "function": {
            "name": getattr(fn, "name", ""),
            "arguments": getattr(fn, "arguments", "") or "{}",
        },
    }


def _tc_flat(tc: Any) -> dict:
    """Flat-shaped tool call for the router (ToolRouter::build_tool_call)."""
    fn = tc.function if hasattr(tc, "function") else {}
    return {
        "name": getattr(fn, "name", ""),
        "arguments": getattr(fn, "arguments", "") or "{}",
        "call_id": getattr(tc, "id", "") or str(time.time_ns()),
    }


def _execute_tool_calls(session: Any, turn: TurnContext,
                        router: ToolRouter, tool_calls: list,
                        emit: Callable[[ToolCallEvent], None]) -> None:
    """Port of handle_output_item_done + in-order tool execution.

    Builds ToolCalls, emits tool_call events, executes (in order; or
    FuturesOrdered-style parallel when configured), records outputs
    into the transcript, emits tool_result events. RespondToModel
    errors are fed back to the model as tool outputs; Fatal errors
    raise.
    """
    calls: list[ToolCall] = []
    respond_messages: list = []
    for tc in tool_calls:
        item = _tc_flat(tc)
        try:
            call = router.build_tool_call(item)
            calls.append(call)
            turn.tools_called.append(call.tool_name)
        except FunctionCallError as fe:
            if fe.kind == "fatal":
                raise FatalError(fe.message)
            respond_messages.append((item.get("id", ""), fe.message))

    # Emit tool_call events (all before execution — UI shows queued calls)
    for call in calls:
        emit(ToolCallEvent(type="tool_call", tool=call.tool_name,
                           args=call.payload, call_id=call.call_id))

    parallel = bool(getattr(getattr(session, "config", None),
                            "parallel_tool_calls", False))
    results = router.run_tool_calls(calls, parallel=parallel)

    for call, result in zip(calls, results):
        if result.output is not None:
            content = result.output.content
            if session.diff_tracker is not None:
                session.diff_tracker.note_tool_output(
                    call.tool_name, call.payload, content)
            session.record_tool_output(call.call_id, content)
            emit(ToolCallEvent(type="tool_result", tool=call.tool_name,
                               content=content, call_id=call.call_id))

    # RespondToModel: synthetic outputs pushed into the transcript so the
    # model can correct itself (Rust FunctionCallError::RespondToModel).
    for call_id, message in respond_messages:
        session.record_tool_output(call_id or str(time.time_ns()), message)
        emit(ToolCallEvent(type="tool_result", tool="(model)",
                           content=message, call_id=call_id))


# ══════════════════════════════════════════════════════════════════════════════
# Helpers
# ══════════════════════════════════════════════════════════════════════════════

def _capture_step(session: Any, turn: TurnContext) -> StepContext:
    mcp_tools = getattr(session, "_mcp_tools", None) or []
    return StepContext.capture(
        turn, mcp_tools=mcp_tools,
        config_snapshot={
            "model": getattr(turn.model_info, "slug", ""),
            "approval_policy": getattr(session, "approval_policy", None),
            "mode": turn.collaboration_mode.mode.value,
        })


def _maybe_time_reminder(session: Any, turn: TurnContext,
                         emit: Callable[[ToolCallEvent], None]) -> None:
    """Port of time_reminder::maybe_record_current_time_reminder.

    The Rust reminder records once per window/period — here once per
    turn so the UI is not spammed every sampling round.
    """
    if not getattr(session, "time_reminders", True):
        return
    if getattr(turn, "_time_reminded", False):
        return
    turn._time_reminded = True
    emit(ToolCallEvent(
        type="reminder",
        content=f"Current time: "
                f"{datetime.now().astimezone().isoformat(timespec='seconds')}",
    ))
