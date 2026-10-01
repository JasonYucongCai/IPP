# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/codex/world_state.py — Context update tracking (Python port of Rust)

Faithful port of the world-state semantics in codex-rs/core/src/session/
world_state.rs and session/turn.rs:

  run_turn owns the step used to seed context; the session records the
  exact model-visible state (`record_context_updates_and_set_reference_
  context_item`) so that mid-turn auto-compaction can re-inject the
  world state (`InitialContextInjection::BeforeLastUserMessage`) after
  summarization. With Feature::DeferredExecutor, world state is only
  re-recorded when it changed between steps.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Optional

from agents.codex.diff_tracker import git_changed_files


@dataclass
class WorldState:
    """Reference world state of one turn (port-lite of Rust WorldState)."""
    reference_changed_files: set = field(default_factory=set)
    reference_turn_id: str = ""
    recorded_at: Optional[float] = None
    _last_known: set = field(default_factory=set)   # for DeferredExecutor

    def changed_since_reference(self, current: set) -> set:
        """Files changed since the reference snapshot was taken."""
        return current - self.reference_changed_files

    def record_if_changed(self, current: set) -> bool:
        """DeferredExecutor port: re-record only when the set changed."""
        if current == self._last_known:
            return False
        self.reference_changed_files = current
        self._last_known = set(current)
        return True

    def injection_text(self, current: Optional[set] = None) -> str:
        """The BeforeLastUserMessage injection block after compaction."""
        files = (current - self.reference_changed_files
                 if current is not None else set())
        if not files:
            return ""
        listed = "\n".join(f"- {f}" for f in sorted(files)[:40])
        more = (f"\n- ... and {len(files) - 40} more"
                if len(files) > 40 else "")
        return ("Files changed since turn start (world state):\n"
                + listed + more)


class WorldStateTracker:
    """Session-scoped tracker of world-state snapshots per turn."""

    def __init__(self):
        self._lock = threading.Lock()
        self._current: Optional[WorldState] = None

    def record_context_updates_and_set_reference_context_item(
            self, session: Any, turn: Any) -> WorldState:
        """Port of Session::record_context_updates_and_set_reference_..."""
        changed = self._collect_changed_files(session, turn)
        with self._lock:
            state = WorldState(
                reference_changed_files=set(changed),
                reference_turn_id=getattr(turn, "turn_id", ""),
                recorded_at=getattr(turn, "started_at", None),
            )
            state._last_known = set(changed)
            self._current = state
        return state

    def record_step_world_state_if_changed(
            self, world_state: WorldState,
            session: Any, turn: Any) -> WorldState:
        """Port of the DeferredExecutor world-state re-record."""
        changed = self._collect_changed_files(session, turn)
        if world_state.record_if_changed(set(changed)):
            world_state.recorded_at = getattr(turn, "started_at", None)
        return world_state

    def current(self) -> Optional[WorldState]:
        with self._lock:
            return self._current

    @staticmethod
    def _collect_changed_files(session: Any, turn: Any) -> set:
        """Union of tool-tracked changes + git status of the workspace."""
        changed: set = set()
        tracker = getattr(session, "diff_tracker", None)
        if tracker is not None:
            changed |= tracker.snapshot_changed_paths()
        cwd = getattr(turn, "cwd", "") or ""
        if cwd:
            changed |= set(git_changed_files(cwd))
        return changed
