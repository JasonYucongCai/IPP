# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/sampling.py — Sampling retry + doom-loop (Rust port)

Port of:
  grok-build-main/crates/codegen/xai-grok-shell/src/session/sampler_turn.rs
      — TransientRetryState: 3 resubmits/step, 10/prompt, 10-min
        window, backoff [2s, 10s, 30s], jittered
  grok-build-main/crates/codegen/xai-grok-sampler/doom_loop.rs
      — exact-repetition signal collector + recovery policy
  grok-build-main/crates/codegen/xai-grok-sampler (SamplingEvent stream)
"""

from __future__ import annotations

import hashlib
import random
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


# ══════════════════════════════════════════════════════════════════════════════
# Sampling events — port of the SamplingEvent stream vocabulary
# ══════════════════════════════════════════════════════════════════════════════

class SamplingEventKind(Enum):
    StreamStarted = "stream_started"
    FirstToken = "first_token"
    ChannelToken = "channel_token"       # {channel: text|reasoning, text}
    ToolCallDelta = "tool_call_delta"
    ToolCallCompleted = "tool_call_completed"
    ResponseCompleted = "response_completed"
    Completed = "completed"
    Failed = "failed"


@dataclass
class SamplingEvent:
    kind: SamplingEventKind
    data: Any = None

    def to_dict(self) -> dict:
        return {"kind": self.kind.value, "data": self.data}


# ══════════════════════════════════════════════════════════════════════════════
# TransientRetryState — port of sampler_turn.rs
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class TransientRetryState:
    """Bounded transient retries per step, per prompt, per window."""

    max_per_step: int = 3
    max_per_prompt: int = 10
    window_seconds: float = 600.0          # 10 minutes
    backoff_sequence: tuple = (2.0, 10.0, 30.0)
    jitter: float = 0.2                    # ±20%

    step_retries: int = 0
    prompt_retries: int = 0
    window_started_at: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock,
                                  repr=False)

    def reset_step(self) -> None:
        with self._lock:
            self.step_retries = 0

    def reset_prompt(self) -> None:
        with self._lock:
            self.prompt_retries = 0
            self.step_retries = 0
            self.window_started_at = time.time()

    def _window_expired(self) -> bool:
        return time.time() - self.window_started_at >= self.window_seconds

    def allow_retry(self) -> bool:
        """True when a transient retry is permitted; consumes a slot."""
        with self._lock:
            if time.time() - self.window_started_at >= self.window_seconds:
                self.prompt_retries = 0
                self.step_retries = 0
                self.window_started_at = time.time()
            if self.step_retries >= self.max_per_step:
                return False
            if self.prompt_retries >= self.max_per_prompt:
                return False
            self.step_retries += 1
            self.prompt_retries += 1
            return True

    def backoff_seconds(self) -> float:
        """Jittered backoff from the sequence (index by prompt_retries)."""
        with self._lock:
            idx = min(self.prompt_retries - 1, len(self.backoff_sequence) - 1)
            base = self.backoff_sequence[max(idx, 0)]
        return base * (1.0 + random.uniform(-self.jitter, self.jitter))

    def stats(self) -> dict:
        with self._lock:
            return {"step_retries": self.step_retries,
                    "prompt_retries": self.prompt_retries,
                    "window_seconds": self.window_seconds}


# ══════════════════════════════════════════════════════════════════════════════
# Doom-loop detection — port of doom_loop.rs
# ══════════════════════════════════════════════════════════════════════════════

class DoomLoopDetector:
    """Exact-repetition signal collector.

    Feeds hashes of (model response content + tool-call signatures);
    when the same signal repeats REPETITION_THRESHOLD times in a row,
    the loop is declared doomed and a recovery policy applies
    (system-reminder re-prompt or stop).
    """

    REPETITION_THRESHOLD = 3

    def __init__(self, threshold: int = REPETITION_THRESHOLD):
        self.threshold = threshold
        self._lock = threading.Lock()
        self._last_hash: Optional[str] = None
        self._streak: int = 0
        self._doomed: bool = False
        self._signals_seen: int = 0

    @staticmethod
    def signal_for(text: str, tool_calls: Optional[list] = None) -> str:
        """The exact-repetition signal (content + tool signatures)."""
        tool_sig = ""
        if tool_calls:
            tool_sig = "|".join(
                f"{tc.get('function', {}).get('name', '')}="
                f"{tc.get('function', {}).get('arguments', '')}"
                for tc in tool_calls)
        raw = f"{text}::{tool_sig}"
        return hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()

    def record(self, text: str, tool_calls: Optional[list] = None) -> bool:
        """Record one response; returns True when the loop is doomed."""
        signal = self.signal_for(text, tool_calls)
        with self._lock:
            self._signals_seen += 1
            if signal == self._last_hash:
                self._streak += 1
                if self._streak >= self.threshold:
                    self._doomed = True
            else:
                self._last_hash = signal
                self._streak = 1
            return self._doomed

    @property
    def is_doomed(self) -> bool:
        with self._lock:
            return self._doomed

    @property
    def streak(self) -> int:
        with self._lock:
            return self._streak

    def recovery_prompt(self) -> str:
        """The system-reminder re-prompt (recovery policy)."""
        return (
            "<system-reminder>\n"
            "You appear to be repeating the same response with no "
            "progress. Change your approach: choose a different tool, "
            "re-read the current state, or stop and report what you "
            "know via task_complete.\n"
            "</system-reminder>")

    def reset(self) -> None:
        with self._lock:
            self._last_hash = None
            self._streak = 0
            self._doomed = False
            self._signals_seen = 0

    def stats(self) -> dict:
        with self._lock:
            return {"streak": self._streak, "doomed": self._doomed,
                    "signals_seen": self._signals_seen}
