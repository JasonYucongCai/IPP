# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/interjections.py — Mid-turn interjections (Rust port)

Port of grok-build-main/crates/common/xai-interjection-core/:

  • InterjectionBuffer — an Arc<Mutex<Vec>>-style FIFO of pending
    mid-turn user messages (steering WITHOUT cancelling the turn).
  • drain_formatted — one framed message per entry, FIFO, never merged.
  • The envelope (format.rs):
        "The user sent a message while you were working:\n
         <user_query>\n{text}\n</user_query>\n
         Make sure to complete any unfinished tasks from previous turns."
  • LARGE_PROMPT_THRESHOLD = 25_000 chars, UTF-8-safe truncation.
  • Stranded interjections (arrived while idle) become standalone
    prompt turns (interject-fallback semantics).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Optional

LARGE_PROMPT_THRESHOLD = 25_000

INTERJECTION_ENVELOPE = (
    "The user sent a message while you were working:\n"
    "<user_query>\n{text}\n</user_query>\n"
    "Make sure to complete any unfinished tasks from previous turns.")

INTERRUPT_FORMAT = "The user interrupted the previous turn:"


def frame_interjection(text: str) -> str:
    """The envelope applied to one interjection (format.rs)."""
    return INTERJECTION_ENVELOPE.format(text=_truncate(text))


def frame_interrupt(text: str) -> str:
    """The framing for text delivered after a fatal cancel."""
    return f"{INTERRUPT_FORMAT}\n{_truncate(text)}"


def frame_user_query(text: str) -> str:
    """Shared <user_query> wrapper (user_query() in format.rs)."""
    return f"<user_query>\n{_truncate(text)}\n</user_query>"


def _truncate(text: str) -> str:
    if len(text) <= LARGE_PROMPT_THRESHOLD:
        return text
    cut = LARGE_PROMPT_THRESHOLD - len(" ... [truncated]")
    # UTF-8-safe: never split a surrogate pair
    while cut > 0 and (ord(text[cut - 1]) & 0xFC00) == 0xDC00:
        cut -= 1
    return text[:cut] + " ... [truncated]"


@dataclass
class PendingInterjection:
    text: str
    at: float = field(default_factory=lambda: __import__("time").time())


class InterjectionBuffer:
    """Thread-safe FIFO of pending mid-turn user messages."""

    def __init__(self):
        self._lock = threading.Lock()
        self._items: list[PendingInterjection] = []

    def push(self, text: str) -> None:
        if not text or not text.strip():
            return
        with self._lock:
            self._items.append(PendingInterjection(text=text.strip()))

    def drain(self) -> list:
        """One framed message per entry, FIFO, never merged."""
        with self._lock:
            items = list(self._items)
            self._items.clear()
        return [frame_interjection(item.text) for item in items]

    def is_empty(self) -> bool:
        with self._lock:
            return not self._items

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)
