# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/claude/transcript.py — Conversation transcript (Claude Code JSONL port)

Reference surface: Claude Code persists every session as a JSONL
transcript and hands hooks its path via stdin (`transcript_path` —
see claude-code-main/plugins/ralph-wiggum/hooks/stop-hook.sh, which
reads the last assistant message from it).

Message format mirrors the real transcript shape:

    {"role": "assistant", "message": {"content": [{"type": "text",
     "text": "..."}], "tool_calls": [...]}}
"""

from __future__ import annotations

import json
import logging
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("codex.claude.transcript")


class TranscriptWriter:
    """Append-only JSONL transcript for one engine session.

    Exposes `path` so hook contexts receive `transcript_path` exactly
    like the real Claude Code hook protocol.
    """

    def __init__(self, session_id: str = "",
                 transcript_dir: str = ""):
        self.session_id = session_id or str(uuid.uuid4())[:12]
        if transcript_dir:
            base = Path(transcript_dir)
        else:
            base = Path(os.path.expanduser("~")) / ".claude" / "transcripts"
        base.mkdir(parents=True, exist_ok=True)
        self.path = str(base / f"{self.session_id}.jsonl")
        self._lock = threading.Lock()
        self._count = 0

    # ── serialization (real transcript message shape) ──────────────────

    @staticmethod
    def serialize_message(msg: dict) -> dict:
        role = msg.get("role", "user")
        content = msg.get("content", "")
        if isinstance(content, str):
            content_items = [{"type": "text", "text": content}]
        else:
            content_items = list(content)
        entry: dict[str, Any] = {
            "role": role,
            "message": {"content": content_items},
        }
        if msg.get("tool_calls"):
            entry["message"]["tool_calls"] = msg["tool_calls"]
        if role == "tool":
            entry["message"]["tool_call_id"] = msg.get("tool_call_id", "")
            entry["message"]["tool_name"] = msg.get("name", "")
        entry["timestamp"] = datetime.now(timezone.utc).isoformat()
        return entry

    # ── write ───────────────────────────────────────────────────────────

    def append(self, msg: dict) -> None:
        """Append one message to the transcript (JSONL)."""
        with self._lock:
            try:
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(self.serialize_message(msg),
                                       ensure_ascii=False) + "\n")
                self._count += 1
            except OSError as e:
                logger.warning("transcript append failed: %s", e)

    def append_batch(self, messages: list) -> None:
        for m in messages:
            self.append(m)

    # ── read (for hooks / resume) ───────────────────────────────────────

    def read_last_assistant_text(self) -> str:
        """Last assistant text of the transcript (the ralph-wiggum pattern)."""
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                last = ""
                for line in f:
                    try:
                        entry = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if entry.get("role") != "assistant":
                        continue
                    content = entry.get("message", {}).get("content", [])
                    text = "".join(
                        c.get("text", "") for c in content
                        if isinstance(c, dict) and c.get("type") == "text")
                    if text:
                        last = text
                return last
        except OSError:
            return ""

    @property
    def count(self) -> int:
        return self._count


def load_transcript_messages(path: str) -> list:
    """Parse a transcript file back into engine message dicts."""
    messages: list = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                role = entry.get("role", "user")
                msg = {"role": role}
                inner = entry.get("message", {})
                content = inner.get("content", [])
                text = "".join(
                    c.get("text", "") for c in content
                    if isinstance(c, dict) and c.get("type") == "text")
                msg["content"] = text
                if inner.get("tool_calls"):
                    msg["tool_calls"] = inner["tool_calls"]
                if inner.get("tool_call_id"):
                    msg["tool_call_id"] = inner["tool_call_id"]
                messages.append(msg)
    except OSError:
        pass
    return messages
