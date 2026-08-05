# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/reminders.py — TodoGate & TodoNudge System Reminders (Grok-style)

Ported from Rust: xai-grok-agent/src/system_reminder.rs

Provides:
  - TodoNudgeConfig: periodic nudges to use todo_write
  - TodoGateConfig: turn-end enforcement gate
  - ReminderPolicy: combines both into a policy
  - SystemReminderManager: evaluates and injects reminders

This helps the agent maintain task discipline — without periodic reminders,
models tend to forget to update todos as they work.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional


# ══════════════════════════════════════════════════════════════════════════════
# Configuration Dataclasses — ported from Rust types
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class TodoNudgeConfig:
    """Periodic reminders to update the todo list.

    Ported from: Rust TodoNudgeConfig

    The agent gets a gentle nudge every N tool calls to update todos.
    This prevents it from doing work without tracking progress.
    """
    enabled: bool = True
    nudge_every_n_calls: int = 5            # Nudge after every N tool calls
    max_nudges_per_turn: int = 2            # Don't nag too much
    nudge_message: str = (
        "Reminder: Update your todo list to reflect the current progress. "
        "Use the manage_todo_list tool to mark completed items and add new ones."
    )


@dataclass
class TodoGateConfig:
    """Turn-end gate that requires todo update before concluding.

    Ported from: Rust TodoGateConfig

    When the agent is about to finish a turn without calling task_complete,
    the gate checks whether todos have been updated. If not, the agent
    gets a final chance to update them.
    """
    enabled: bool = True
    require_update_in_last_n_calls: int = 3  # Must have updated todo in last N calls
    gate_message: str = (
        "Before finishing, please update your todo list to reflect the current state "
        "of all tasks. Use manage_todo_list to mark completed items."
    )
    max_gate_retries: int = 1                # Only gate once per turn


@dataclass
class ReminderPolicy:
    """Combined reminder policy for an agent.

    Ported from: Rust ReminderPolicy
    """
    enabled: bool = True
    todo_nudge: TodoNudgeConfig = field(default_factory=TodoNudgeConfig)
    todo_gate: TodoGateConfig = field(default_factory=TodoGateConfig)


# ══════════════════════════════════════════════════════════════════════════════
# SystemReminderManager
# ══════════════════════════════════════════════════════════════════════════════

class SystemReminderManager:
    """Manages system reminders during the agent loop.

    Usage:
        mgr = SystemReminderManager()
        mgr.policy = ReminderPolicy()

        # After each tool call:
        nudge = mgr.evaluate_todo_nudge()
        if nudge:
            messages.append({"role": "system", "content": nudge})

        # At end of turn:
        gate = mgr.evaluate_todo_gate(todo_updated_recently=False)
        if gate:
            messages.append({"role": "system", "content": gate})
    """

    def __init__(self, policy: Optional[ReminderPolicy] = None):
        self.policy = policy or ReminderPolicy()
        self._nudge_count_this_turn: int = 0
        self._tool_calls_since_last_nudge: int = 0
        self._tool_calls_since_last_todo: int = 0
        self._gate_applied_this_turn: bool = False
        self._last_nudge_time: float = 0.0
        self._turn_start_time: float = time.time()

    # ── Turn lifecycle ────────────────────────────────────────────────

    def start_turn(self) -> None:
        """Reset per-turn counters at the start of a new turn."""
        self._nudge_count_this_turn = 0
        self._tool_calls_since_last_nudge = 0
        self._tool_calls_since_last_todo = 0
        self._gate_applied_this_turn = False
        self._turn_start_time = time.time()

    def on_tool_call(self, tool_name: str) -> None:
        """Called after each tool execution."""
        self._tool_calls_since_last_nudge += 1
        self._tool_calls_since_last_todo += 1

        # Track todo-related tools
        if tool_name in ("manage_todo_list", "ManageTodoList", "plan", "Plan",
                         "task_complete", "TaskComplete"):
            self._tool_calls_since_last_todo = 0

        # Reset nudge counter if we just nudged
        if tool_name == "__system_reminder__":
            self._tool_calls_since_last_nudge = 0

    # ── Todo Nudge ────────────────────────────────────────────────────

    def evaluate_todo_nudge(self) -> Optional[str]:
        """Check if a todo nudge should be sent.

        Returns a reminder string if the nudge conditions are met, otherwise None.

        Conditions:
          1. Policy must be enabled
          2. TodoNudge must be enabled
          3. Nudge count this turn < max
          4. Tool calls since last nudge >= threshold
          5. Tool calls since last todo update >= threshold (agent hasn't updated recently)
        """
        if not self.policy.enabled:
            return None
        if not self.policy.todo_nudge.enabled:
            return None
        if self._nudge_count_this_turn >= self.policy.todo_nudge.max_nudges_per_turn:
            return None
        if self._tool_calls_since_last_nudge < self.policy.todo_nudge.nudge_every_n_calls:
            return None
        if self._tool_calls_since_last_todo < self.policy.todo_nudge.nudge_every_n_calls:
            return None  # Agent has been updating todos, no need to nudge

        self._nudge_count_this_turn += 1
        self._tool_calls_since_last_nudge = 0
        self._last_nudge_time = time.time()
        return self.policy.todo_nudge.nudge_message

    # ── Todo Gate ─────────────────────────────────────────────────────

    def evaluate_todo_gate(self, tool_calls_this_turn: list[str] = None) -> Optional[str]:
        """Check if the todo gate should be enforced.

        Conditions:
          1. Policy must be enabled
          2. TodoGate must be enabled
          3. Gate hasn't been applied this turn yet
          4. Agent hasn't updated todos recently
          5. Agent didn't call task_complete
        """
        if not self.policy.enabled:
            return None
        if not self.policy.todo_gate.enabled:
            return None
        if self._gate_applied_this_turn:
            return None
        if self._tool_calls_since_last_todo < self.policy.todo_gate.require_update_in_last_n_calls:
            return None  # Agent has been good about updating todos

        # Check if task_complete was called
        if tool_calls_this_turn and any(
            name in ("task_complete", "TaskComplete") for name in tool_calls_this_turn
        ):
            return None

        self._gate_applied_this_turn = True
        return self.policy.todo_gate.gate_message

    # ── General system reminder tag ───────────────────────────────────

    def get_system_reminder_tag(self) -> str:
        """Get the system reminder tag used for role='system' messages."""
        return "[SYSTEM REMINDER]"

    def wrap_as_system_message(self, reminder_text: str) -> dict:
        """Wrap a reminder as a system-role message."""
        return {
            "role": "system",
            "content": f"{self.get_system_reminder_tag()} {reminder_text}",
        }

    def reset(self) -> None:
        """Reset all state."""
        self.start_turn()
        self._last_nudge_time = 0.0
