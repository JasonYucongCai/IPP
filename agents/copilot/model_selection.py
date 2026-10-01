# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/copilot/model_selection.py — Model selection (VS Code port)

Port of:
  vscode-main/.../chat/common/chatSelectedModel.ts
  vscode-main/.../chat/browser/defaultModelContribution.ts

Selection key: chat.currentLanguageModel.{location} — persisted per
location (panel / editor-inline / terminal), vendor-qualified ids.
Resolution: ① live selection ② persisted preference ③ default model.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Optional

logger = logging.getLogger("codex.model_selection")

KEY_TEMPLATE = "chat.currentLanguageModel.{location}"


class ChatModelSelection:
    """Per-location persisted model selection (profile storage port).

    Persistence is a JSON file under ~/.vscode-copilot-local/ (the
    platform's profile stand-in).
    """

    def __init__(self, storage_dir: str = ""):
        self._dir = Path(storage_dir or os.path.join(
            os.path.expanduser("~"), ".vscode-copilot-local"))
        self._dir.mkdir(parents=True, exist_ok=True)
        self._path = self._dir / "chatModelSelections.json"
        self._lock = threading.Lock()
        self._data: dict = {}
        self._live: dict = {}            # live selection (widget-scoped)
        self._load()

    def _load(self) -> None:
        try:
            if self._path.is_file():
                self._data = json.loads(
                    self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self._data = {}

    def _save(self) -> None:
        try:
            self._path.write_text(json.dumps(self._data, indent=2),
                                  encoding="utf-8")
        except OSError as e:
            logger.warning("model selection save failed: %s", e)

    def key_for(self, location: str) -> str:
        return KEY_TEMPLATE.format(location=location)

    # ── API ─────────────────────────────────────────────────────────────

    def set(self, location: str, model_id: str) -> None:
        with self._lock:
            self._data[self.key_for(location)] = model_id
            self._save()

    def get(self, location: str) -> Optional[str]:
        with self._lock:
            live = self._live.get(location)
            if live:
                return live
            return self._data.get(self.key_for(location))

    def set_live(self, location: str, model_id: str) -> None:
        """Live (widget-scoped) selection — not persisted."""
        with self._lock:
            self._live[location] = model_id

    def clear_live(self, location: str) -> None:
        with self._lock:
            self._live.pop(location, None)

    def resolve(self, location: str, default_model: str) -> str:
        """① live ② persisted ③ default."""
        return self.get(location) or default_model

    def all_selections(self) -> dict:
        with self._lock:
            return dict(self._data)


# Module-level singleton (the platform's single profile)
_selection: Optional[ChatModelSelection] = None
_selection_lock = threading.Lock()


def get_model_selection() -> ChatModelSelection:
    global _selection
    with _selection_lock:
        if _selection is None:
            _selection = ChatModelSelection()
        return _selection
