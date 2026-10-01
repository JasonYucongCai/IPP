# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/token_estimation.py — Token estimation (Rust port)

Port of grok-build-main/crates/common/xai-token-estimation/:

  BYTES_PER_TOKEN = 4          (the grok bytes/4 heuristic)
  IMAGE_TOKEN_ESTIMATE = 765
  usage_percentage()           — the auto-compact gate input
  estimate_chars()             — chars from token counts
"""

from __future__ import annotations

from typing import Any, Optional

BYTES_PER_TOKEN = 4
IMAGE_TOKEN_ESTIMATE = 765


def estimate_tokens(text: str) -> int:
    """Bytes / 4 heuristic (grok's single source for context math)."""
    if not text:
        return 0
    return max(1, len(text.encode("utf-8", errors="replace")) // BYTES_PER_TOKEN)


def estimate_history_tokens(messages: list) -> int:
    """Token estimate of a whole conversation (messages = dicts)."""
    total = 0
    for msg in messages or []:
        content = msg.get("content", "") if isinstance(msg, dict) else str(msg)
        if isinstance(content, list):          # multimodal blocks
            content = " ".join(
                str(c.get("text", "")) if isinstance(c, dict) else str(c)
                for c in content)
        total += estimate_tokens(str(content)) + 4   # per-message overhead
    return total


def usage_percentage(used_tokens: int, context_window: int) -> float:
    """Port of usage_percentage — fraction of the context window used."""
    if context_window <= 0:
        return 0.0
    return used_tokens / context_window


def exceeds_threshold(used_tokens: int, context_window: int,
                      threshold_percent: float) -> bool:
    """Port of xai_token_estimation::exceeds_threshold — the
    should_auto_compact gate (default threshold 85%)."""
    return usage_percentage(used_tokens, context_window) * 100 \
        >= threshold_percent


def estimate_chars(tokens: int) -> int:
    """Rough char budget from a token budget."""
    return tokens * BYTES_PER_TOKEN
