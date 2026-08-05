# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/laziness.py — Laziness Detection & Doom-Loop Recovery (Grok-style)

Ported from Rust: xai-grok-shell session/acp_session_impl/laziness.rs

Detects when a model is stuck in a loop:
  - Repeating the same response
  - Making no progress after multiple rounds
  - Getting stuck on a single tool
  - Producing only trivial output

Triggers recovery:
  - Inject system reminder to break the loop
  - Switch to a different model variant
  - Force task_complete after too many rounds
"""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

logger = logging.getLogger("codex.grok.laziness")


class LazinessLevel(Enum):
    """Severity of detected laziness."""
    NONE = "none"                # Everything normal
    MILD = "mild"                # Slight repetition, keep watching
    MODERATE = "moderate"        # Clear signs of being stuck
    SEVERE = "severe"            # Definitely stuck, need intervention
    FATAL = "fatal"              # Must stop now — stuck beyond recovery


@dataclass
class LazinessSignal:
    """A detected signal that the model may be stuck."""
    type: str                    # "repetition", "no_progress", "stuck_tool", "trivial"
    level: LazinessLevel
    detail: str
    detected_at: float = field(default_factory=time.time)


@dataclass
class LazinessConfig:
    """Configuration for laziness detection."""
    enabled: bool = True
    repetition_hash_window: int = 3       # Compare last N responses for repetition
    max_repeating_responses: int = 3       # Consecutive identical responses → MILD
    max_repeating_responses_severe: int = 5  # → SEVERE
    max_rounds_without_progress: int = 8   # Rounds without file changes → MODERATE
    max_rounds_single_tool: int = 5        # Rounds using only one tool → MODERATE
    max_consecutive_web: int = 6           # Consecutive web_search/web_fetch → FATAL
    trivial_output_min_chars: int = 10     # Output shorter than this is "trivial"
    max_trivial_consecutive: int = 3       # Consecutive trivial outputs → MILD
    recovery_nudge_enabled: bool = True    # Inject system reminder
    recovery_model_switch_enabled: bool = False  # Switch model on severe


class LazinessDetector:
    """Detects and helps recover from model laziness / doom loops.

    Usage:
        detector = LazinessDetector()
        detector.on_turn_start()
        detector.on_response(text, tool_calls)
        if detector.is_stuck():
            nudge = detector.get_recovery_nudge()
            messages.append({"role": "system", "content": nudge})
    """

    def __init__(self, config: Optional[LazinessConfig] = None):
        self.config = config or LazinessConfig()
        self._response_hashes: list[str] = []
        self._response_texts: list[str] = []
        self._tools_used_this_session: dict[str, int] = {}
        self._consecutive_single_tool: int = 0
        self._consecutive_web_calls: int = 0
        self._last_tool_name: str = ""
        self._rounds_since_progress: int = 0
        self._consecutive_trivial: int = 0
        self._total_rounds: int = 0
        self._signals: list[LazinessSignal] = []
        self._interventions: int = 0
        self._max_interventions: int = 3

    # ── Turn lifecycle ──────────────────────────────────────────────

    def on_turn_start(self) -> None:
        """Reset per-turn state."""
        self._total_rounds += 1

    def on_response(self, text: str, tool_calls: list[str] = None) -> LazinessLevel:
        """Process a model response and detect laziness.

        Returns the current laziness level.
        """
        tool_calls = tool_calls or []

        # ── Repetition detection ────────────────────────────────────
        text_hash = hashlib.md5(text.encode()).hexdigest()
        self._response_hashes.append(text_hash)
        self._response_texts.append(text)

        if len(self._response_hashes) > self.config.repetition_hash_window:
            self._response_hashes.pop(0)
            self._response_texts.pop(0)

        # Count identical hashes in window
        hash_counts = {}
        for h in self._response_hashes:
            hash_counts[h] = hash_counts.get(h, 0) + 1

        max_repeat = max(hash_counts.values()) if hash_counts else 1
        if max_repeat >= self.config.max_repeating_responses_severe:
            self._add_signal(LazinessSignal("repetition", LazinessLevel.SEVERE,
                                           f"Response repeated {max_repeat} times in window"))
        elif max_repeat >= self.config.max_repeating_responses:
            self._add_signal(LazinessSignal("repetition", LazinessLevel.MILD,
                                           f"Response repeated {max_repeat} times"))

        # ── Single-tool detection ───────────────────────────────────
        unique_tools: set = set()
        if tool_calls:
            for name in tool_calls:
                self._tools_used_this_session[name] = self._tools_used_this_session.get(name, 0) + 1

            unique_tools = set(tool_calls)
            if len(unique_tools) == 1 and list(unique_tools)[0] == self._last_tool_name:
                self._consecutive_single_tool += 1
            else:
                self._consecutive_single_tool = 1
            self._last_tool_name = list(unique_tools)[0] if unique_tools else ""
        else:
            self._consecutive_single_tool = 0

        if self._consecutive_single_tool >= self.config.max_rounds_single_tool:
            self._add_signal(LazinessSignal("stuck_tool", LazinessLevel.MODERATE,
                                           f"Stuck on tool '{self._last_tool_name}' for {self._consecutive_single_tool} rounds"))

        # ── Stuck web retry detection ─────────────────────────────
        web_tools = {"web_search", "web_fetch", "fetch_webpage"}
        is_web_call = any(t in web_tools for t in (tool_calls or []))
        if is_web_call:
            self._consecutive_web_calls += 1
        else:
            self._consecutive_web_calls = 0

        if self._consecutive_web_calls >= self.config.max_consecutive_web:
            self._add_signal(LazinessSignal(
                "stuck_web", LazinessLevel.FATAL,
                f"{self._consecutive_web_calls} consecutive web calls — stuck in retry loop"))

        # ── Progress detection ──────────────────────────────────────
        # "Progress" = any edit tool was used, or new tool was introduced
        edit_tools = {"write_file", "create_file", "replace_string", "apply_patch",
                     "multi_replace_string", "create_directory", "edit_file"}
        has_progress = any(t in edit_tools for t in tool_calls) or len(unique_tools) > 2

        if has_progress:
            self._rounds_since_progress = 0
        else:
            self._rounds_since_progress += 1

        if self._rounds_since_progress >= self.config.max_rounds_without_progress:
            self._add_signal(LazinessSignal("no_progress", LazinessLevel.MODERATE,
                                           f"No progress for {self._rounds_since_progress} rounds"))

        # ── Trivial output detection ────────────────────────────────
        if len(text) < self.config.trivial_output_min_chars and not tool_calls:
            self._consecutive_trivial += 1
        else:
            self._consecutive_trivial = 0

        if self._consecutive_trivial >= self.config.max_trivial_consecutive:
            self._add_signal(LazinessSignal("trivial", LazinessLevel.MILD,
                                           f"{self._consecutive_trivial} consecutive trivial responses"))

        return self.current_level

    # ── Query ───────────────────────────────────────────────────────

    @property
    def current_level(self) -> LazinessLevel:
        """Get the current worst laziness level."""
        if not self._signals:
            return LazinessLevel.NONE
        levels = [s.level for s in self._signals]
        for level in [LazinessLevel.SEVERE, LazinessLevel.MODERATE, LazinessLevel.MILD]:
            if level in levels:
                return level
        return LazinessLevel.NONE

    def is_stuck(self) -> bool:
        """Check if the model appears to be stuck."""
        return self.current_level in (LazinessLevel.MODERATE, LazinessLevel.SEVERE)

    def is_fatal(self) -> bool:
        """Check if the model is irretrievably stuck — must stop."""
        return self.current_level == LazinessLevel.FATAL

    # ── Recovery ────────────────────────────────────────────────────

    def get_recovery_nudge(self) -> Optional[str]:
        """Generate a recovery nudge message.

        Returns a system message to inject, or None if not needed.
        """
        if not self.config.recovery_nudge_enabled:
            return None
        if self._interventions >= self._max_interventions:
            return None
        if self.current_level == LazinessLevel.NONE:
            return None

        self._interventions += 1

        level = self.current_level
        if level == LazinessLevel.SEVERE:
            return (
                "[SYSTEM] You appear to be stuck in a loop. Please take a different approach:\n"
                "1. Re-read the task requirements carefully\n"
                "2. Try a completely different strategy\n"
                "3. If truly done, call task_complete\n"
                "4. If blocked, explain what's blocking you and ask for help"
            )
        elif level == LazinessLevel.MODERATE:
            return (
                "[SYSTEM] You've been working on this for a while. Consider:\n"
                "1. What progress have you actually made?\n"
                "2. Is there a simpler approach?\n"
                "3. Should you update your todo list?\n"
                "4. If done, call task_complete."
            )
        else:  # MILD
            return (
                "[SYSTEM] Quick check: are you making progress? "
                "Update your todo list if needed."
            )

    def get_recovery_action(self) -> Optional[str]:
        """Get a recommended recovery action. Returns 'nudge', 'switch_model', or None."""
        if self.current_level == LazinessLevel.SEVERE and self.config.recovery_model_switch_enabled:
            if self._interventions < self._max_interventions:
                return "switch_model"
        if self.current_level != LazinessLevel.NONE:
            return "nudge"
        return None

    # ── Internal ────────────────────────────────────────────────────

    def _add_signal(self, signal: LazinessSignal) -> None:
        """Add a laziness signal, deduplicating by type."""
        # Replace existing signal of same type
        self._signals = [s for s in self._signals if s.type != signal.type]
        self._signals.append(signal)
        logger.debug(f"Laziness: [{signal.level.value}] {signal.type}: {signal.detail}")

    def reset(self) -> None:
        """Reset all laziness state."""
        self._response_hashes.clear()
        self._response_texts.clear()
        self._tools_used_this_session.clear()
        self._consecutive_single_tool = 0
        self._consecutive_web_calls = 0
        self._last_tool_name = ""
        self._rounds_since_progress = 0
        self._consecutive_trivial = 0
        self._total_rounds = 0
        self._signals.clear()
        self._interventions = 0

    def get_summary(self) -> dict:
        """Get a summary of laziness detection state."""
        return {
            "level": self.current_level.value,
            "total_rounds": self._total_rounds,
            "signals": [{"type": s.type, "level": s.level.value, "detail": s.detail}
                       for s in self._signals],
            "interventions": self._interventions,
            "most_used_tool": max(self._tools_used_this_session.items(), key=lambda x: x[1])
            if self._tools_used_this_session else None,
        }
