# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/goal.py — Structured Goal Tracking System (Grok-style)

Ported from Rust: xai-grok-shell session/acp_session_impl/goal.rs

Provides:
  - Goal: structured task with token budgets, verification stages, continuations
  - GoalManager: tracks active goals through the agent lifecycle
  - GoalStatus: lifecycle states for goals

Used by: GrokEngine, update_goal tool, /goal slash command
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


# ══════════════════════════════════════════════════════════════════════════════
# Goal Status Enum
# ══════════════════════════════════════════════════════════════════════════════

class GoalStatus(Enum):
    """Lifecycle states for a goal. Ported from Grok's goal state machine."""
    PENDING = "pending"             # Created but not yet started
    IN_PROGRESS = "in_progress"     # Currently being worked on
    BLOCKED = "blocked"             # Waiting for user or external input
    VERIFYING = "verifying"         # Checking completion criteria
    COMPLETED = "completed"         # Successfully finished
    FAILED = "failed"               # Could not complete
    CANCELLED = "cancelled"         # Explicitly cancelled


class VerificationStage(Enum):
    """Stages of goal verification."""
    NOT_STARTED = "not_started"
    SELF_CHECK = "self_check"       # Agent verifying its own work
    TESTING = "testing"             # Running tests / validation
    USER_REVIEW = "user_review"     # Waiting for user confirmation
    COMPLETED = "completed"


# ══════════════════════════════════════════════════════════════════════════════
# Goal Data Structure
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class Goal:
    """A structured goal — ported from Grok's goal tracking.

    Goals break large tasks into trackable units with:
      - Token budgets (max tokens to spend on this goal)
      - Verification stages (self-check → test → user review)
      - Continuation directives (what to do next)
      - Progress tracking
    """
    # ── Identity ──────────────────────────────────────────────────────
    goal_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    title: str = ""
    description: str = ""

    # ── Status ────────────────────────────────────────────────────────
    status: GoalStatus = GoalStatus.PENDING
    verification_stage: VerificationStage = VerificationStage.NOT_STARTED

    # ── Budgets ───────────────────────────────────────────────────────
    token_budget: int = 0              # Max tokens for this goal (0 = unlimited)
    tokens_used: int = 0               # Tokens consumed so far
    max_tool_rounds: int = 0           # Max tool-calling rounds (0 = unlimited)
    rounds_used: int = 0               # Rounds consumed so far

    # ── Continuation ──────────────────────────────────────────────────
    continuation_directive: str = ""    # Instructions for the next session
    next_goal_id: str = ""             # Chain to another goal on completion

    # ── Verification ──────────────────────────────────────────────────
    completion_criteria: list[str] = field(default_factory=list)
    failure_conditions: list[str] = field(default_factory=list)
    verification_notes: str = ""

    # ── Metadata ──────────────────────────────────────────────────────
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    completed_at: Optional[float] = None
    parent_goal_id: str = ""           # For nested goals
    tags: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    # ── Convenience methods ───────────────────────────────────────────

    def is_active(self) -> bool:
        return self.status in (GoalStatus.PENDING, GoalStatus.IN_PROGRESS, GoalStatus.VERIFYING)

    def is_terminal(self) -> bool:
        return self.status in (GoalStatus.COMPLETED, GoalStatus.FAILED, GoalStatus.CANCELLED)

    def budget_exhausted(self) -> bool:
        if self.token_budget > 0 and self.tokens_used >= self.token_budget:
            return True
        if self.max_tool_rounds > 0 and self.rounds_used >= self.max_tool_rounds:
            return True
        return False

    def progress_pct(self) -> float:
        """Estimate progress as percentage (based on token budget)."""
        if self.token_budget > 0:
            return min(100.0, (self.tokens_used / self.token_budget) * 100)
        return 0.0

    def to_dict(self) -> dict:
        return {
            "goal_id": self.goal_id,
            "title": self.title,
            "description": self.description,
            "status": self.status.value,
            "verification_stage": self.verification_stage.value,
            "token_budget": self.token_budget,
            "tokens_used": self.tokens_used,
            "max_tool_rounds": self.max_tool_rounds,
            "rounds_used": self.rounds_used,
            "continuation_directive": self.continuation_directive,
            "next_goal_id": self.next_goal_id,
            "completion_criteria": self.completion_criteria,
            "failure_conditions": self.failure_conditions,
            "verification_notes": self.verification_notes,
            "progress_pct": self.progress_pct(),
            "parent_goal_id": self.parent_goal_id,
            "tags": self.tags,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Goal":
        return cls(
            goal_id=d.get("goal_id", uuid.uuid4().hex[:8]),
            title=d.get("title", ""),
            description=d.get("description", ""),
            status=GoalStatus(d.get("status", "pending")),
            verification_stage=VerificationStage(d.get("verification_stage", "not_started")),
            token_budget=d.get("token_budget", 0),
            tokens_used=d.get("tokens_used", 0),
            max_tool_rounds=d.get("max_tool_rounds", 0),
            rounds_used=d.get("rounds_used", 0),
            continuation_directive=d.get("continuation_directive", ""),
            next_goal_id=d.get("next_goal_id", ""),
            completion_criteria=d.get("completion_criteria", []),
            failure_conditions=d.get("failure_conditions", []),
            verification_notes=d.get("verification_notes", ""),
            parent_goal_id=d.get("parent_goal_id", ""),
            tags=d.get("tags", []),
            metadata=d.get("metadata", {}),
        )


# ══════════════════════════════════════════════════════════════════════════════
# GoalManager — manages the lifecycle of goals within an agent session
# ══════════════════════════════════════════════════════════════════════════════

class GoalManager:
    """Manages goal lifecycle within an agent session.

    Ported from: Grok's goal session implementation.

    Usage:
        gm = GoalManager()
        goal = gm.create_goal("Implement login", "Build OAuth login flow", token_budget=50000)
        gm.start_goal(goal.goal_id)
        # ... agent works ...
        gm.add_tokens(goal.goal_id, 12000)
        gm.complete_goal(goal.goal_id, "All tests pass")
    """

    def __init__(self):
        self._goals: dict[str, Goal] = {}
        self._active_goal_id: Optional[str] = None
        self._goal_stack: list[str] = []          # For nested goals
        self._completed_count: int = 0
        self._failed_count: int = 0

    # ── CRUD ──────────────────────────────────────────────────────────

    def create_goal(
        self,
        title: str,
        description: str = "",
        *,
        token_budget: int = 0,
        max_tool_rounds: int = 0,
        completion_criteria: list[str] = None,
        parent_goal_id: str = "",
        tags: list[str] = None,
        continuation_directive: str = "",
    ) -> Goal:
        """Create a new goal."""
        goal = Goal(
            title=title,
            description=description,
            token_budget=token_budget,
            max_tool_rounds=max_tool_rounds,
            completion_criteria=completion_criteria or [],
            parent_goal_id=parent_goal_id,
            tags=tags or [],
            continuation_directive=continuation_directive,
        )
        self._goals[goal.goal_id] = goal
        return goal

    def get_goal(self, goal_id: str) -> Optional[Goal]:
        """Get a goal by ID."""
        return self._goals.get(goal_id)

    def update_goal(self, goal_id: str, **kwargs) -> Optional[Goal]:
        """Update goal fields."""
        goal = self._goals.get(goal_id)
        if not goal:
            return None
        for key, value in kwargs.items():
            if hasattr(goal, key):
                setattr(goal, key, value)
        goal.updated_at = time.time()
        return goal

    def delete_goal(self, goal_id: str) -> bool:
        """Delete a goal."""
        if goal_id in self._goals:
            del self._goals[goal_id]
            if self._active_goal_id == goal_id:
                self._active_goal_id = None
            return True
        return False

    # ── Lifecycle ─────────────────────────────────────────────────────

    def start_goal(self, goal_id: str) -> bool:
        """Mark a goal as in-progress and set as active."""
        goal = self._goals.get(goal_id)
        if not goal or goal.is_terminal():
            return False

        # Push current active goal onto stack
        if self._active_goal_id and self._active_goal_id != goal_id:
            self._goal_stack.append(self._active_goal_id)

        goal.status = GoalStatus.IN_PROGRESS
        goal.updated_at = time.time()
        self._active_goal_id = goal_id
        return True

    def complete_goal(self, goal_id: str, notes: str = "") -> bool:
        """Mark a goal as completed."""
        goal = self._goals.get(goal_id)
        if not goal:
            return False
        goal.status = GoalStatus.COMPLETED
        goal.verification_stage = VerificationStage.COMPLETED
        goal.verification_notes = notes
        goal.completed_at = time.time()
        goal.updated_at = time.time()
        self._completed_count += 1

        # Resume parent goal if any
        if self._active_goal_id == goal_id:
            self._active_goal_id = self._goal_stack.pop() if self._goal_stack else None

        return True

    def fail_goal(self, goal_id: str, reason: str = "") -> bool:
        """Mark a goal as failed."""
        goal = self._goals.get(goal_id)
        if not goal:
            return False
        goal.status = GoalStatus.FAILED
        goal.verification_notes = reason
        goal.updated_at = time.time()
        self._failed_count += 1

        if self._active_goal_id == goal_id:
            self._active_goal_id = self._goal_stack.pop() if self._goal_stack else None

        return True

    def cancel_goal(self, goal_id: str) -> bool:
        """Cancel a goal."""
        goal = self._goals.get(goal_id)
        if not goal:
            return False
        goal.status = GoalStatus.CANCELLED
        goal.updated_at = time.time()

        if self._active_goal_id == goal_id:
            self._active_goal_id = self._goal_stack.pop() if self._goal_stack else None

        return True

    def block_goal(self, goal_id: str, reason: str = "") -> bool:
        """Mark a goal as blocked (waiting for input)."""
        goal = self._goals.get(goal_id)
        if not goal:
            return False
        goal.status = GoalStatus.BLOCKED
        goal.verification_notes = reason
        goal.updated_at = time.time()
        return True

    def unblock_goal(self, goal_id: str) -> bool:
        """Resume a blocked goal."""
        goal = self._goals.get(goal_id)
        if not goal or goal.status != GoalStatus.BLOCKED:
            return False
        goal.status = GoalStatus.IN_PROGRESS
        goal.updated_at = time.time()
        return True

    # ── Budget tracking ───────────────────────────────────────────────

    def add_tokens(self, goal_id: str, tokens: int) -> None:
        """Add token usage to a goal."""
        goal = self._goals.get(goal_id)
        if goal:
            goal.tokens_used += tokens
            if goal.budget_exhausted() and goal.is_active():
                goal.status = GoalStatus.BLOCKED
                goal.verification_notes = f"Token budget exhausted ({goal.tokens_used}/{goal.token_budget})"

    def add_round(self, goal_id: str) -> None:
        """Increment the round counter for a goal."""
        goal = self._goals.get(goal_id)
        if goal:
            goal.rounds_used += 1
            if goal.budget_exhausted() and goal.is_active():
                goal.status = GoalStatus.BLOCKED
                goal.verification_notes = f"Round budget exhausted ({goal.rounds_used}/{goal.max_tool_rounds})"

    # ── Queries ───────────────────────────────────────────────────────

    @property
    def active_goal(self) -> Optional[Goal]:
        """Get the currently active goal."""
        if self._active_goal_id:
            return self._goals.get(self._active_goal_id)
        return None

    def list_active(self) -> list[Goal]:
        """List all non-terminal goals."""
        return [g for g in self._goals.values() if g.is_active()]

    def list_completed(self) -> list[Goal]:
        """List all completed goals."""
        return [g for g in self._goals.values() if g.status == GoalStatus.COMPLETED]

    def list_all(self) -> list[Goal]:
        """List all goals."""
        return list(self._goals.values())

    def get_summary(self) -> dict:
        """Get a summary of all goals."""
        goals = self.list_all()
        return {
            "total": len(goals),
            "active": len(self.list_active()),
            "completed": self._completed_count,
            "failed": self._failed_count,
            "current": self.active_goal.to_dict() if self.active_goal else None,
            "goals": [g.to_dict() for g in goals],
        }

    def get_continuation_context(self) -> str:
        """Build continuation context for chaining goals.

        When a session resumes, this provides the model with context about
        what was happening and what to do next.
        """
        active = self.list_active()
        if not active:
            return ""

        lines = ["## Active Goals"]
        for goal in active:
            lines.append(f"- **{goal.title}** ({goal.status.value})")
            if goal.continuation_directive:
                lines.append(f"  Next: {goal.continuation_directive}")
            if goal.completion_criteria:
                lines.append(f"  Criteria: {', '.join(goal.completion_criteria)}")
            if goal.verification_notes:
                lines.append(f"  Notes: {goal.verification_notes}")
        return "\n".join(lines)

    def reset(self) -> None:
        """Clear all goals."""
        self._goals.clear()
        self._active_goal_id = None
        self._goal_stack.clear()
        self._completed_count = 0
        self._failed_count = 0


# ── Helper: classify goal status from text ──────────────────────────────

def classify_goal_status(text: str) -> GoalStatus:
    """Try to classify a goal's status from natural language."""
    text_lower = text.lower()
    if any(w in text_lower for w in ("complete", "done", "finished", "success")):
        return GoalStatus.COMPLETED
    if any(w in text_lower for w in ("fail", "error", "cannot", "unable")):
        return GoalStatus.FAILED
    if any(w in text_lower for w in ("block", "wait", "need", "require", "depend")):
        return GoalStatus.BLOCKED
    if any(w in text_lower for w in ("cancel", "stop", "abort")):
        return GoalStatus.CANCELLED
    if any(w in text_lower for w in ("test", "verify", "check", "review")):
        return GoalStatus.VERIFYING
    if any(w in text_lower for w in ("start", "begin", "work", "progress")):
        return GoalStatus.IN_PROGRESS
    return GoalStatus.PENDING
