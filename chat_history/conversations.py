"""Persistent web conversations, owned by the chat_history IPP node."""

import json
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path


class ConversationStore:
    def __init__(self, root: Path = None):
        self.root = root or Path(__file__).resolve().parent / ".codex" / "conversations"
        self._lock = threading.RLock()

    def _path(self, session_id: str) -> Path:
        if not isinstance(session_id, str) or not re.fullmatch(r"[a-f0-9]{32}|_default", session_id):
            raise ValueError("Invalid conversation ID")
        return self.root / f"{session_id}.json"

    def create(self, engine_type: str) -> dict:
        session_id = uuid.uuid4().hex
        session = {"id": session_id, "title": "New chat", "engine_type": engine_type,
                   "updated_at": datetime.now(timezone.utc).isoformat(),
                   "messages": [], "state": []}
        return self.save(session)

    def save(self, session: dict) -> dict:
        if not isinstance(session, dict):
            raise ValueError("Invalid conversation")
        path = self._path(session.get("id"))
        if not isinstance(session.get("messages"), list) or not isinstance(session.get("state"), list):
            raise ValueError("Invalid conversation messages")
        session = {**session, "updated_at": datetime.now(timezone.utc).isoformat()}
        encoded = json.dumps(session, ensure_ascii=False, default=str)
        if len(encoded.encode("utf-8")) > 8_000_000:
            raise ValueError("Conversation exceeds storage limit")
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(encoded, encoding="utf-8")
            temporary.replace(path)
        return {key: session[key] for key in ("id", "title", "engine_type", "updated_at", "messages")}

    def load(self, session_id: str) -> dict | None:
        path = self._path(session_id)
        with self._lock:
            return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def list(self) -> list[dict]:
        with self._lock:
            if not self.root.is_dir():
                return []
            sessions = []
            for path in self.root.glob("*.json"):
                try:
                    item = json.loads(path.read_text(encoding="utf-8"))
                    sessions.append({key: item[key] for key in
                                     ("id", "title", "engine_type", "updated_at")})
                except (OSError, ValueError, KeyError):
                    continue
            return sorted(sessions, key=lambda item: item["updated_at"], reverse=True)[:100]

    def delete(self, session_id: str) -> bool:
        path = self._path(session_id)
        with self._lock:
            if not path.is_file():
                return False
            path.unlink()
            return True


_STORE = ConversationStore()


def get_conversation_store() -> ConversationStore:
    return _STORE