# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/codex/budget.py — Token budget / context-window status (Python port)

Faithful port of the context-window accounting in:

  codex-rs/core/src/session/context_window.rs  →  context_window_token_status
  codex-rs/core/src/session/token_budget.rs    →  maybe_record (UI counter)

Token estimation uses the chars/4 heuristic (no tiktoken in this
platform); the thresholds mirror the Rust budget shape:

  full window limit reached  →  hard stop (ContextWindowExceededError)
  auto-compact scope limit   →  run_auto_compact (ContextLimit, MidTurn)
  tokens_until_compaction    →  proactive counter (recorded to the UI)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger("codex.budget")


def estimate_tokens(text: str) -> int:
    """Token estimate for prompt budgeting (chars / 4)."""
    return max(0, len(text or "")) // 4


def estimate_history_tokens(history: list) -> int:
    """Estimate the model-visible token count of the conversation."""
    total = 0
    for m in history or []:
        content = m.get("content", "") if isinstance(m, dict) else str(m)
        if isinstance(content, list):      # multimodal content blocks
            content = " ".join(
                str(c.get("text", "")) if isinstance(c, dict) else str(c)
                for c in content)
        total += estimate_tokens(str(content)) + 4   # per-message overhead
    return total


@dataclass
class TokenBudget:
    """Budget configuration (Rust model config token limits)."""
    full_context_window: int = 1_000_000      # model context size
    max_output_tokens: int = 8_192
    auto_compact_scope_limit: int = 800_000   # trigger mid-turn compaction
    compaction_headroom: int = 50_000         # keep headroom after compact

    @property
    def tokens_until_compaction(self) -> int:
        return max(0, self.auto_compact_scope_limit)


@dataclass
class TokenStatus:
    """Port of the post-sampling token status (context_window.rs)."""
    active_context_tokens: int = 0
    auto_compact_scope_tokens: int = 0
    estimated_token_count: int = 0
    tokens_until_compaction: int = 0
    auto_compact_scope_limit: int = 0
    full_context_window_limit: int = 0
    token_limit_reached: bool = False
    full_context_window_limit_reached: bool = False

    def as_dict(self) -> dict:
        return {
            "active_context_tokens": self.active_context_tokens,
            "estimated_token_count": self.estimated_token_count,
            "tokens_until_compaction": self.tokens_until_compaction,
            "auto_compact_scope_limit": self.auto_compact_scope_limit,
            "full_context_window_limit": self.full_context_window_limit,
            "token_limit_reached": self.token_limit_reached,
            "full_context_window_limit_reached":
                self.full_context_window_limit_reached,
        }


def context_window_token_status(session: Any, turn: Any) -> TokenStatus:
    """Port of context_window::context_window_token_status.

    active_context_tokens = estimated prompt size of the live history;
    token_limit_reached = the auto-compact scope limit was hit (triggers
    run_auto_compact in the turn loop).
    """
    budget: TokenBudget = getattr(session, "token_budget", TokenBudget())
    history = getattr(session, "messages", []) or []
    active = estimate_history_tokens(history)
    status = TokenStatus(
        active_context_tokens=active,
        auto_compact_scope_tokens=active,
        estimated_token_count=active,
        tokens_until_compaction=max(0, budget.auto_compact_scope_limit - active),
        auto_compact_scope_limit=budget.auto_compact_scope_limit,
        full_context_window_limit=budget.full_context_window,
        token_limit_reached=active >= budget.auto_compact_scope_limit,
        full_context_window_limit_reached=(
            active >= budget.full_context_window - budget.max_output_tokens),
    )
    return status


def maybe_record(session: Any, turn: Any,
                 tokens_until_compaction: int) -> None:
    """Port of token_budget::maybe_record — surface the budget counter
    as a UI tool event (unknown types are ignored gracefully by the UI)."""
    emit_tool = getattr(session, "emit_tool_event", None)
    if emit_tool is None:
        return
    from agents.codex.events import ToolCallEvent
    emit_tool(ToolCallEvent(
        type="token_budget",
        usage={"tokens_until_compaction": tokens_until_compaction},
        content=f"Tokens until compaction: {tokens_until_compaction}",
    ))


def tokens_until_compaction_for(session: Any, turn: Any) -> int:
    return context_window_token_status(session, turn).tokens_until_compaction
