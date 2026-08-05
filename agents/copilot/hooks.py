# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/copilot/hooks.py — Extensible Hook System

Copilot equivalent: IChatHookService (SessionStart, Stop, Subagent hooks)

Hooks allow injecting custom behavior at key points in the agent lifecycle:
  - session_start:    First turn of a session
  - user_prompt_submit: Before the LLM call
  - stop:             Loop about to exit (can block continuation)
  - tool_pre_invoke:  Before a tool executes
  - tool_post_invoke: After a tool executes
  - subagent_start:   Sub-agent spawned
  - subagent_stop:    Sub-agent loop about to exit
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

logger = logging.getLogger("codex.hooks")


@dataclass
class HookResult:
    """Result of a hook execution."""
    event: str = ""
    should_block: bool = False
    block_reason: str = ""
    injected_text: str = ""              # Text to inject into the conversation
    modified_context: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class HookContext:
    """Context passed to hook handlers."""
    event: str = ""                      # session_start, stop, etc.
    session_id: str = ""
    request_id: str = ""
    agent_name: str = ""
    mode: str = "agent"
    messages: list[dict] = field(default_factory=list)
    tool_calls_this_turn: list[dict] = field(default_factory=list)
    total_tool_rounds: int = 0
    tokens_used: int = 0
    tokens_remaining: int = 0
    is_subagent: bool = False
    final_response: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


# Hook handler type
HookHandler = Callable[[HookContext], HookResult]


class HookSystem:
    """Manages hook registration and execution.

    Usage:
        hooks = HookSystem()
        hooks.register("stop", my_stop_handler)
        result = await hooks.execute("stop", context)
        if result.should_block:
            print(f"Blocked: {result.block_reason}")
    """

    # Standard hook events
    SESSION_START = "session_start"
    USER_PROMPT_SUBMIT = "user_prompt_submit"
    STOP = "stop"
    TOOL_PRE_INVOKE = "tool_pre_invoke"
    TOOL_POST_INVOKE = "tool_post_invoke"
    SUBAGENT_START = "subagent_start"
    SUBAGENT_STOP = "subagent_stop"
    COMPACTION = "compaction"
    ERROR = "error"

    def __init__(self):
        self._handlers: dict[str, list[HookHandler]] = {}
        self._enabled = True

    # ── Registration ─────────────────────────────────────────────

    def register(self, event: str, handler: HookHandler) -> Callable[[], None]:
        """Register a handler for an event. Returns an unregister function."""
        if event not in self._handlers:
            self._handlers[event] = []
        self._handlers[event].append(handler)
        logger.debug(f"Registered hook: {event} ({len(self._handlers[event])} handlers)")

        def unregister():
            if event in self._handlers and handler in self._handlers[event]:
                self._handlers[event].remove(handler)

        return unregister

    def register_many(self, handlers: dict[str, list[HookHandler]]) -> None:
        """Register multiple handlers at once."""
        for event, handler_list in handlers.items():
            for handler in handler_list:
                self.register(event, handler)

    def clear(self, event: Optional[str] = None) -> None:
        """Clear handlers. If event is None, clear all."""
        if event:
            self._handlers.pop(event, None)
        else:
            self._handlers.clear()

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._enabled = value

    # ── Execution ───────────────────────────────────────────────

    async def execute(self, event: str, context: HookContext) -> HookResult:
        """Execute all handlers for an event.

        Handlers are called in registration order. If any handler
        returns should_block=True, subsequent handlers are skipped
        and the block result is returned immediately.
        """
        if not self._enabled:
            return HookResult(event=event)

        handlers = self._handlers.get(event, [])
        if not handlers:
            return HookResult(event=event)

        context.event = event
        combined = HookResult(event=event)
        combined.metadata["handler_count"] = len(handlers)

        for i, handler in enumerate(handlers):
            try:
                result = handler(context)
            except Exception as e:
                logger.exception(f"Hook handler {i} for {event} failed")
                continue

            # Merge injected text
            if result.injected_text:
                combined.injected_text += ("\n" if combined.injected_text else "") + result.injected_text

            # Merge modified context
            combined.modified_context.update(result.modified_context)

            # Merge metadata
            combined.metadata.update(result.metadata)

            # Block?
            if result.should_block:
                combined.should_block = True
                combined.block_reason = result.block_reason
                logger.info(f"Hook {event} blocked by handler {i}: {result.block_reason}")
                return combined

        return combined

    async def execute_all(self, events: list[tuple[str, HookContext]]) -> dict[str, HookResult]:
        """Execute multiple events and return results keyed by event name."""
        results = {}
        for event, context in events:
            results[event] = await self.execute(event, context)
        return results


# ── Built-in hooks ──────────────────────────────────────────────

def create_content_policy_hook() -> HookHandler:
    """Hook that checks model output for policy violations."""
    BLOCKED_PATTERNS = [
        "I am an AI language model",
        "As an AI language model",
        "I cannot assist with",
    ]

    def handler(ctx: HookContext) -> HookResult:
        if ctx.event != HookSystem.STOP:
            return HookResult()
        text = ctx.final_response.lower()
        for pattern in BLOCKED_PATTERNS:
            if pattern.lower() in text:
                return HookResult(
                    should_block=True,
                    block_reason=f"Response contains refusal pattern: {pattern}",
                )
        return HookResult()

    return handler


def create_token_budget_hook(warning_threshold: float = 0.8) -> HookHandler:
    """Hook that warns when approaching context limit."""

    def handler(ctx: HookContext) -> HookResult:
        if ctx.tokens_remaining <= 0:
            return HookResult()
        ratio = ctx.tokens_used / (ctx.tokens_used + ctx.tokens_remaining) if (ctx.tokens_used + ctx.tokens_remaining) > 0 else 0
        if ratio > warning_threshold:
            return HookResult(
                injected_text=f"\n[SYSTEM NOTE: Context window is {ratio:.0%} full. "
                f"Consider summarizing or compacting soon.]",
            )
        return HookResult()

    return handler
