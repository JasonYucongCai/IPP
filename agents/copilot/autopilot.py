# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/copilot/autopilot.py — Autopilot Controller

Copilot equivalent: ToolCallingLoop autopilot methods + shouldAutopilotContinue()

Detects task completion and auto-continues until the task is done.
Two modes:
  - Standard: Checks for task_complete tool call. Nudges the model if not called.
  - Advanced: Uses a small classifier model to determine if the task is satisfied.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger("codex.autopilot")


class AutopilotController:
    """Manages autopilot continuation logic.

    Usage:
        ap = AutopilotController(max_extra_rounds=5)
        if ap.should_continue(messages, final_response):
            continuation = ap.get_continuation_message()
            # Feed continuation back to the loop
    """

    MAX_NUDGE_RETRIES = 3
    MAX_EXTRA_ROUNDS = 10

    def __init__(self, max_extra_rounds: int = MAX_EXTRA_ROUNDS):
        self.max_extra_rounds = max_extra_rounds
        self._nudge_count = 0
        self._extra_rounds_used = 0
        self._task_complete_called = False
        self._last_nudge_reason = ""

    # ── Detection ───────────────────────────────────────────────

    def is_task_complete(self, response: str, tool_calls: list[dict] = None) -> bool:
        """Check if the task is complete based on the response and tool calls.

        Detection methods:
        1. task_complete tool was called (strongest signal)
        2. Response contains [TASK_COMPLETE] marker
        """
        if tool_calls:
            for tc in tool_calls:
                name = tc.get("function", {}).get("name", "")
                if name == "task_complete":
                    self._task_complete_called = True
                    return True

        if response and "[TASK_COMPLETE]" in response:
            self._task_complete_called = True
            return True

        # Check for explicit completion indicators
        completion_markers = [
            "TASK_COMPLETE",
            "The task is now complete",
            "Everything is done",
            "All steps completed",
        ]
        for marker in completion_markers:
            if marker in response:
                return True

        return False

    def should_continue(self, messages: list[dict], final_response: str) -> bool:
        """Determine whether the agent should continue or stop.

        Returns True if the agent should make another attempt.
        """
        # Already called task_complete → stop
        if self._task_complete_called:
            return False

        # Exhausted extra rounds
        if self._extra_rounds_used >= self.max_extra_rounds:
            logger.info(f"Autopilot: exhausted {self.max_extra_rounds} extra rounds, stopping")
            return False

        # Check if the response looks complete
        if self._response_looks_complete(final_response):
            return False

        # Has more work to do
        self._extra_rounds_used += 1
        return True

    def get_continuation_message(self) -> str:
        """Generate a continuation nudge message."""
        self._nudge_count += 1

        if self._nudge_count >= self.MAX_NUDGE_RETRIES:
            return (
                "[SYSTEM] You have been working on this task for several rounds. "
                "Please provide a clear summary of what you've accomplished and what remains. "
                "If the task is complete, call task_complete."
            )

        nudges = [
            "Please continue. What's the next step?",
            "Keep going. Make sure to track your progress with manage_todo_list.",
            "Continue with the remaining steps. What still needs to be done?",
        ]
        return nudges[(self._nudge_count - 1) % len(nudges)]

    # ── Helpers ────────────────────────────────────────────────

    def _response_looks_complete(self, response: str) -> bool:
        """Heuristic: does the response look like a final answer (not mid-task)?"""
        if not response:
            return True

        # If the last line ends with a question mark, probably not done
        lines = [l.strip() for l in response.strip().split("\n") if l.strip()]
        if not lines:
            return True
        if lines[-1].endswith("?"):
            return False

        # If the response is very short and mentions continuing, not done
        mid_task_indicators = [
            "let me",
            "i'll start",
            "first, let me",
            "next, i'll",
            "continuing",
            "still working",
        ]
        response_lower = response.lower()[:200]
        for indicator in mid_task_indicators:
            if indicator in response_lower:
                return False

        return True

    def reset(self) -> None:
        """Reset autopilot state for a new session."""
        self._nudge_count = 0
        self._extra_rounds_used = 0
        self._task_complete_called = False
        self._last_nudge_reason = ""

    def get_state(self) -> dict[str, Any]:
        return {
            "nudge_count": self._nudge_count,
            "extra_rounds_used": self._extra_rounds_used,
            "max_extra_rounds": self.max_extra_rounds,
            "task_complete_called": self._task_complete_called,
        }
