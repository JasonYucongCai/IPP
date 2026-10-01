# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/hunk_tracker.py — Per-file hunk tracking (Rust port)

Port of grok-build-main/crates/common/xai-hunk-tracker/:

  • tracks per-file diffs with Agent / External attribution
  • record_agent_write(file, before, after) → HunkEntry
  • get_all_hunks() / hunk events
  • HunkAction::Accept / Reject — per-hunk keep/undo decisions
"""

from __future__ import annotations

import difflib
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("codex.hunk_tracker")


class HunkAttribution(Enum):
    Agent = "agent"
    External = "external"


class HunkAction(Enum):
    Accept = "accept"
    Reject = "reject"


class HunkState(Enum):
    Pending = "pending"
    Accepted = "accepted"
    Rejected = "rejected"


@dataclass
class HunkEntry:
    """One tracked file diff."""
    path: str
    before: Optional[str] = None
    after: Optional[str] = None
    attribution: HunkAttribution = HunkAttribution.Agent
    state: HunkState = HunkState.Pending
    hunk_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    recorded_at: float = field(default_factory=time.time)

    def diff(self) -> str:
        before_lines = (self.before or "").splitlines()
        after_lines = (self.after or "").splitlines()
        return "\n".join(difflib.unified_diff(
            before_lines, after_lines,
            fromfile=f"a/{Path(self.path).name}",
            tofile=f"b/{Path(self.path).name}", lineterm=""))

    def to_dict(self) -> dict:
        return {"hunk_id": self.hunk_id, "path": self.path,
                "attribution": self.attribution.value,
                "state": self.state.value, "diff": self.diff()}


class HunkTracker:
    """Tracks agent-made file edits for review (accept/reject)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._hunks: dict[str, HunkEntry] = {}
        self._listeners: list = []

    def record_agent_write(self, path: str, before: str,
                           after: str) -> HunkEntry:
        with self._lock:
            entry = HunkEntry(path=str(path), before=before, after=after,
                              attribution=HunkAttribution.Agent)
            self._hunks[entry.hunk_id] = entry
            return entry

    def record_external_change(self, path: str,
                               after: Optional[str] = None) -> HunkEntry:
        with self._lock:
            entry = HunkEntry(path=str(path), after=after,
                              attribution=HunkAttribution.External)
            self._hunks[entry.hunk_id] = entry
            return entry

    def get_all_hunks(self) -> list:
        with self._lock:
            return list(self._hunks.values())

    def hunks_for_path(self, path: str) -> list:
        with self._lock:
            return [h for h in self._hunks.values() if h.path == path]

    # ── accept / reject ─────────────────────────────────────────────────

    def accept(self, hunk_id: str) -> bool:
        with self._lock:
            entry = self._hunks.get(hunk_id)
            if entry is None:
                return False
            entry.state = HunkState.Accepted
            return True

    def reject(self, hunk_id: str, restore_fn=None) -> bool:
        """Reject one hunk; with restore_fn the file is written back."""
        with self._lock:
            entry = self._hunks.get(hunk_id)
            if entry is None:
                return False
            entry.state = HunkState.Rejected
        if restore_fn is not None and entry.before is not None:
            try:
                restore_fn(entry.path, entry.before)
            except OSError as e:
                logger.warning("hunk restore %s failed: %s", entry.path, e)
        return True

    def accept_all_for_path(self, path: str) -> int:
        accepted = 0
        with self._lock:
            for entry in self._hunks.values():
                if entry.path == path and entry.state == HunkState.Pending:
                    entry.state = HunkState.Accepted
                    accepted += 1
        return accepted

    def pending_hunks(self) -> list:
        with self._lock:
            return [h for h in self._hunks.values()
                    if h.state == HunkState.Pending]

    def summary(self) -> dict:
        with self._lock:
            pending = sum(1 for h in self._hunks.values()
                          if h.state == HunkState.Pending)
            accepted = sum(1 for h in self._hunks.values()
                           if h.state == HunkState.Accepted)
            rejected = sum(1 for h in self._hunks.values()
                           if h.state == HunkState.Rejected)
            return {"total": len(self._hunks),
                    "pending": pending,
                    "accepted": accepted,
                    "rejected": rejected}

    def reset(self) -> None:
        with self._lock:
            self._hunks.clear()
