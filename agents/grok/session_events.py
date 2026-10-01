# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/session_events.py — Session event log (Rust port)

Port of grok-build-main/crates/codegen/xai-grok-session-events/:

  • per-session events.jsonl (schema 1.0), append-only
  • Event enum: TurnStarted, PhaseChanged, FirstToken, LoopStarted,
    ToolStarted/ToolCompleted, PermissionRequested/Resolved,
    TurnEnded, Interjected, YoloToggled, GoalClassifierFired,
    TodoGateFired/Exhausted, LazinessClassifierFired/NudgeFired,
    McpToolCall
  • EventWriter (append JSONL) + EventTracker (running-turn state
    that derives events)
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("codex.session_events")

SCHEMA_VERSION = "1.0"


import enum


class TurnPhase(enum.Enum):
    """Port of session-events Phase — the pager's progress chrome."""
    WaitingForModel = "waiting_for_model"
    StreamingText = "streaming_text"
    StreamingReasoning = "streaming_reasoning"
    ToolExecution = "tool_execution"
    PermissionPrompt = "permission_prompt"


class EventWriter:
    """Append-only JSONL writer for one session's events.jsonl."""

    def __init__(self, session_id: str = "", events_dir: str = ""):
        self.session_id = session_id or f"sess_{uuid.uuid4().hex[:8]}"
        if events_dir:
            base = Path(events_dir)
        else:
            base = Path(os.path.expanduser("~")) / ".grok" / "sessions" \
                / self.session_id
        base.mkdir(parents=True, exist_ok=True)
        self.path = str(base / "events.jsonl")
        self._lock = threading.Lock()
        self._count = 0

    def append(self, event: dict) -> None:
        record = {
            "schema_version": SCHEMA_VERSION,
            "session_id": self.session_id,
            "timestamp_ms": int(time.time() * 1000),
            "event": event,
        }
        with self._lock:
            try:
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
                self._count += 1
            except OSError as e:
                logger.warning("events.jsonl append failed: %s", e)

    @property
    def count(self) -> int:
        return self._count


class EventTracker:
    """Running-turn state that derives session events (EventTracker port)."""

    def __init__(self, session_id: str = "", events_dir: str = ""):
        self.writer = EventWriter(session_id, events_dir)
        self._lock = threading.Lock()
        self._turn_id: Optional[str] = None
        self._loop_index: int = 0
        self._phase: Optional[TurnPhase] = None
        self._first_token_seen = False
        self._tool_started_at: dict = {}
        self._permission_wait_started_at: Optional[float] = None
        self._yolo = False

    # ── event emitters (one method per Rust event variant) ──────────────

    def turn_started(self, *, model_id: str = "", yolo: bool = False,
                     session_relationship: str = "primary") -> None:
        with self._lock:
            self._turn_id = f"turn_{uuid.uuid4().hex[:8]}"
            self._loop_index = 0
            self._first_token_seen = False
            self._yolo = yolo
        self.writer.append({
            "type": "TurnStarted",
            "turn_id": self._turn_id,
            "model_id": model_id,
            "yolo_mode": yolo,
            "session_relationship": session_relationship,
        })

    def phase_changed(self, phase: TurnPhase) -> None:
        with self._lock:
            if phase == self._phase:
                return
            self._phase = phase
        self.writer.append({"type": "PhaseChanged",
                            "phase": phase.value})

    def first_token(self) -> None:
        with self._lock:
            if self._first_token_seen:
                return
            self._first_token_seen = True
        self.writer.append({"type": "FirstToken"})

    def loop_started(self, loop_index: int) -> None:
        self.writer.append({"type": "LoopStarted",
                            "loop_index": loop_index})

    def tool_started(self, tool_name: str, call_id: str = "") -> None:
        with self._lock:
            self._tool_started_at[call_id or tool_name] = time.time()
        self.writer.append({"type": "ToolStarted", "tool_name": tool_name,
                            "call_id": call_id})

    def tool_completed(self, tool_name: str, *, call_id: str = "",
                       outcome: str = "success") -> None:
        with self._lock:
            started = self._tool_started_at.pop(call_id or tool_name, None)
        duration_ms = int((time.time() - started) * 1000) if started else 0
        self.writer.append({"type": "ToolCompleted",
                            "tool_name": tool_name, "call_id": call_id,
                            "outcome": outcome,
                            "duration_ms": duration_ms})

    def permission_requested(self, tool_name: str = "") -> None:
        with self._lock:
            self._permission_wait_started_at = time.time()
        self.writer.append({"type": "PermissionRequested",
                            "tool_name": tool_name})

    def permission_resolved(self, decision: str) -> None:
        with self._lock:
            started = self._permission_wait_started_at
            self._permission_wait_started_at = None
        wait_ms = int((time.time() - started) * 1000) if started else 0
        self.writer.append({"type": "PermissionResolved",
                            "decision": decision, "wait_ms": wait_ms})

    def turn_ended(self, *, outcome: str = "completed",
                   cancellation_category: str = "") -> None:
        self.writer.append({"type": "TurnEnded", "outcome": outcome,
                            "cancellation_category": cancellation_category})

    def interjected(self, source: str = "direct") -> None:
        self.writer.append({"type": "Interjected", "source": source})

    def yolo_toggled(self, enabled: bool) -> None:
        self.writer.append({"type": "YoloToggled", "enabled": enabled})

    def goal_classifier_fired(self, outcome: str) -> None:
        self.writer.append({"type": "GoalClassifierFired",
                            "outcome": outcome})

    def todo_gate_fired(self) -> None:
        self.writer.append({"type": "TodoGateFired"})

    def todo_gate_exhausted(self) -> None:
        self.writer.append({"type": "TodoGateExhausted"})

    def laziness_classifier_fired(self, level: str = "") -> None:
        self.writer.append({"type": "LazinessClassifierFired",
                            "level": level})

    def laziness_nudge_fired(self) -> None:
        self.writer.append({"type": "LazinessNudgeFired"})

    def mcp_tool_call(self, server: str = "", tool: str = "") -> None:
        self.writer.append({"type": "McpToolCall", "server": server,
                            "tool": tool})

    def reset_turn(self) -> None:
        with self._lock:
            self._turn_id = None
            self._phase = None
            self._first_token_seen = False
            self._tool_started_at.clear()
            self._permission_wait_started_at = None

    def stats(self) -> dict:
        return {"events": self.writer.count}
