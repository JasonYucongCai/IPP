# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/session_persistence.py — Session persistence (Rust port)

Port of the persistence layer described by the grok-build session
design (chat_history.jsonl + summary.json + replay-based resume):

  • chat_history.jsonl — append-only ConversationItem v1 log
  • summary.json      — last agent message + token totals
  • replay()          — rebuild messages from the JSONL
  • resume            — load a previous session into a ChatState

Companion: active_sessions.py — ~/.grok/active_sessions.json
(register on open, unregister on clean exit, collect_crashed()).
"""

from __future__ import annotations

import json
import logging
import os
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("codex.persistence")


class SessionStore:
    """One session's durable files."""

    def __init__(self, session_id: str = "", sessions_dir: str = ""):
        self.session_id = session_id or f"sess_{uuid.uuid4().hex[:8]}"
        if sessions_dir:
            base = Path(sessions_dir)
        else:
            base = Path(os.path.expanduser("~")) / ".grok" / "sessions"
        self.dir = base / self.session_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.chat_history_path = self.dir / "chat_history.jsonl"
        self.summary_path = self.dir / "summary.json"
        self._lock = threading.Lock()

    # ── append ─────────────────────────────────────────────────────────

    def append_message(self, msg: dict) -> None:
        record = {
            "schema_version": "v1",
            "session_id": self.session_id,
            "message": _sanitize(msg),
        }
        with self._lock:
            try:
                with open(self.chat_history_path, "a",
                          encoding="utf-8") as f:
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
            except OSError as e:
                logger.warning("chat_history append failed: %s", e)

    def append_messages(self, messages: list) -> None:
        for msg in messages:
            self.append_message(msg)

    # ── summary ────────────────────────────────────────────────────────

    def write_summary(self, *, last_message: str = "",
                      total_tokens: int = 0,
                      model_id: str = "") -> None:
        summary = {"session_id": self.session_id,
                   "last_agent_message": last_message,
                   "total_tokens": total_tokens,
                   "model_id": model_id,
                   "message_count": self.message_count()}
        with self._lock:
            try:
                self.summary_path.write_text(
                    json.dumps(summary, ensure_ascii=False, indent=2),
                    encoding="utf-8")
            except OSError as e:
                logger.warning("summary write failed: %s", e)

    def read_summary(self) -> dict:
        try:
            return json.loads(self.summary_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    # ── replay / resume ────────────────────────────────────────────────

    def replay(self) -> list:
        """Rebuild the message list from chat_history.jsonl."""
        messages: list = []
        try:
            with open(self.chat_history_path, "r",
                      encoding="utf-8") as f:
                for line in f:
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    messages.append(dict(record.get("message", {})))
        except OSError:
            pass
        return messages

    def message_count(self) -> int:
        count = 0
        try:
            with open(self.chat_history_path, "r",
                      encoding="utf-8") as f:
                for _ in f:
                    count += 1
        except OSError:
            pass
        return count

    def snapshot_to_dict(self) -> dict:
        return {"session_id": self.session_id,
                "messages": self.replay(),
                "summary": self.read_summary()}


def _sanitize(msg: dict) -> dict:
    """JSON-safe message copy (tool_calls preserved verbatim)."""
    out = {}
    for key, value in msg.items():
        if isinstance(value, (str, int, float, bool, type(None))):
            out[key] = value
        elif isinstance(value, (list, dict)):
            try:
                json.dumps(value)
                out[key] = value
            except (TypeError, ValueError):
                out[key] = str(value)
        else:
            out[key] = str(value)
    return out


# ══════════════════════════════════════════════════════════════════════════════
# Active sessions — port of xai-grok-active-sessions
# ══════════════════════════════════════════════════════════════════════════════

class ActiveSessions:
    """~/.grok/active_sessions.json — the running-session registry."""

    def __init__(self, grok_home: str = ""):
        base = Path(grok_home) if grok_home else \
            Path(os.environ.get("GROK_HOME", Path.home() / ".grok"))
        base.mkdir(parents=True, exist_ok=True)
        self.path = base / "active_sessions.json"
        self._lock = threading.Lock()

    def _load(self) -> dict:
        try:
            if self.path.is_file():
                return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
        return {"sessions": []}

    def _save(self, data: dict) -> None:
        try:
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                           encoding="utf-8")
            tmp.replace(self.path)
        except OSError as e:
            logger.warning("active_sessions save failed: %s", e)

    def register(self, session_id: str, cwd: str, pid: Optional[int] = None
                 ) -> None:
        import time as _time
        with self._lock:
            data = self._load()
            sessions = [s for s in data["sessions"]
                        if s.get("session_id") != session_id]
            sessions.append({"session_id": session_id, "pid": pid or os.getpid(),
                             "cwd": cwd,
                             "opened_at": int(_time.time())})
            data["sessions"] = sessions
            self._save(data)

    def unregister(self, session_id: str) -> None:
        with self._lock:
            data = self._load()
            data["sessions"] = [s for s in data["sessions"]
                                if s.get("session_id") != session_id]
            self._save(data)

    def collect_crashed(self) -> list:
        """Dead-PID orphans — candidates for crash recovery/resume."""
        import psutil  # noqa: F401  — optional; degrade gracefully
        crashed = []
        try:
            with self._lock:
                data = self._load()
            for s in data["sessions"]:
                pid = int(s.get("pid", 0))
                if pid and not _pid_alive(pid):
                    crashed.append(s)
        except Exception:
            pass
        return crashed

    def list_active(self) -> list:
        with self._lock:
            return list(self._load()["sessions"])


def _pid_alive(pid: int) -> bool:
    try:
        import psutil
        return psutil.pid_exists(pid)
    except ImportError:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
