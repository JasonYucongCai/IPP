# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/codex/input_queue.py — Pending input / mailbox (Python port of Rust)

Faithful port of codex-rs/core/src/session/input_queue.rs:

  • User steering submitted while the model is running is buffered as
    pending input and drained between sampling requests (run_turn).
  • Mailbox items (inter-agent messages, e.g. spawned sub-agents) are
    queued session-wide and delivered only when the active turn accepts
    mailbox delivery.
  • At turn start, fresh turn input is sampled BEFORE pending input is
    drained (run_turn: `can_drain_pending_input = input.is_empty()`).

Thread-safe: steering arrives from other threads while the turn loop
runs in the request thread.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class MailItem:
    """Inter-agent mailbox message (port-lite of InterAgentCommunication)."""
    sender: str = ""          # sender thread/agent id
    kind: str = "message"     # message | result | notification
    content: str = ""
    at: float = field(default_factory=time.time)


class TurnInputQueue:
    """Turn-local pending input (Rust TurnInputQueue)."""

    def __init__(self):
        self.items: list = []

    def has_user_input(self) -> bool:
        return bool(self.items)

    def clear(self) -> None:
        self.items.clear()


class InputQueue:
    """Session-scoped pending input + active-turn mailbox delivery."""

    def __init__(self):
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._pending: list = []            # steer items for the active turn
        self._mailbox: deque = deque()      # mailbox mails (session-scoped)
        self._accepts_mailbox: bool = False

    # ── submission ────────────────────────────────────────────────────────

    def submit(self, item: Any, *, mailbox: bool = False) -> None:
        """Append pending input for the active turn (or mailbox mail)."""
        with self._cond:
            if mailbox:
                self._mailbox.append(item)
            else:
                self._pending.append(item)
            self._cond.notify_all()

    def submit_user_message(self, content: str) -> None:
        """Steer the running turn with a user message (Rust Op::Steer)."""
        self.submit({"role": "user", "content": content})

    # ── active-turn protocol (port of accept_mailbox_delivery_for_*) ──────

    def accept_mailbox_delivery_for_current_turn(self) -> None:
        with self._cond:
            self._accepts_mailbox = True

    def reject_mailbox_delivery(self) -> None:
        with self._cond:
            self._accepts_mailbox = False

    # ── drain ─────────────────────────────────────────────────────────────

    def get_pending_input(self) -> list:
        """Drain pending input; mailbox items only if the turn accepts them.

        Port of InputQueue::get_pending_input: turn-local steer input is
        split off; if empty and the turn accepts mailbox delivery, the
        pending mails are drained into the result.
        """
        with self._cond:
            pending = list(self._pending)
            self._pending.clear()
            if not pending and self._accepts_mailbox:
                mails = list(self._mailbox)
                self._mailbox.clear()
                return pending + [self._mail_to_input(m) for m in mails]
            return pending

    @staticmethod
    def _mail_to_input(mail: MailItem) -> dict:
        return {"role": "user",
                "content": (f"[{mail.sender}] {mail.content}"
                            if mail.sender else mail.content)}

    def has_pending_input(self) -> bool:
        with self._cond:
            if self._pending:
                return True
            if self._accepts_mailbox and self._mailbox:
                return True
            return False

    def has_pending_mailbox_items(self) -> bool:
        with self._cond:
            return bool(self._mailbox)

    def clear_pending(self) -> None:
        """Port of InputQueue::clear_pending — drop buffered turn input."""
        with self._cond:
            self._pending.clear()
            self._accepts_mailbox = False

    def take_mailbox_items(self) -> list:
        with self._cond:
            mails = list(self._mailbox)
            self._mailbox.clear()
            return mails

    def wait_for_activity(self, timeout: Optional[float] = None) -> bool:
        """Block until input arrives (steering wait). Returns had-input."""
        with self._cond:
            if self._pending or self._mailbox:
                return True
            self._cond.wait(timeout)
            return bool(self._pending or self._mailbox)

    def __len__(self) -> int:
        with self._cond:
            return len(self._pending) + len(self._mailbox)
