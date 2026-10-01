# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/copilot/edit_session.py — Chat editing session (VS Code port-lite)

Port of:
  vscode-main/.../chat/common/editing/chatEditingService.ts
  vscode-main/.../chat/browser/chatEditing/chatEditingSession.ts

The agentic edit flow: agent emits textEdit/workspaceEdit progress
(and the editFile tool streams edits) → the editing session applies
them to live buffers grouped under UNDO STOPS → per-file entries go
Modified → the user Keeps (Accepted) or Undoes (restoreSnapshot →
Rejected).

This Python port operates on workspace FILES (the platform has no live
editor): each request snapshots file contents (restoreSnapshot), edits
apply immediately, diffs between requests/stops are computed, and
accept/reject flip entry state.
"""

from __future__ import annotations

import difflib
import logging
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("codex.edit_session")

MAX_SNAPSHOT_BYTES = 2_000_000


import enum


class EntryState(enum.Enum):
    Initial = "initial"
    Streaming = "streaming"
    Modified = "modified"
    Accepted = "accepted"
    Rejected = "rejected"
    Deleted = "deleted"


@dataclass
class ModifiedFileEntry:
    """Port of IModifiedFileEntry — one edited file's state."""
    uri: str                                   # absolute path
    state: EntryState = EntryState.Modified
    before: Optional[str] = None               # snapshot content
    after: Optional[str] = None                # current (edited) content
    truncated: bool = False

    def diff(self) -> str:
        if self.before is None:
            before_lines = []
        else:
            before_lines = self.before.splitlines()
        after_lines = (self.after or "").splitlines()
        return "\n".join(difflib.unified_diff(
            before_lines, after_lines,
            fromfile=f"a/{Path(self.uri).name}",
            tofile=f"b/{Path(self.uri).name}", lineterm=""))

    def to_dict(self) -> dict:
        return {"uri": self.uri, "state": self.state.value,
                "diff": self.diff(), "truncated": self.truncated}


class StreamingEdits:
    """Port of IStreamingEdits — buffer for one file's edit stream."""

    def __init__(self, entry: ModifiedFileEntry):
        self._entry = entry
        self._buffer: list[str] = []

    def push_text(self, edits: list, is_last: bool = False) -> None:
        for edit in edits:
            if isinstance(edit, dict):
                self._buffer.append(str(edit.get("text", "")))
            else:
                self._buffer.append(str(edit))
        if is_last:
            self.complete()

    def complete(self) -> None:
        self._entry.after = "".join(self._buffer)
        self._entry.state = EntryState.Modified


class ChatEditingSession:
    """One session's edit bookkeeping (keep/undo per request)."""

    def __init__(self, session_id: str = "", workspace_root: str = ""):
        self.session_id = session_id or f"editsess_{uuid.uuid4().hex[:8]}"
        self.workspace_root = workspace_root
        self._lock = threading.Lock()
        self._entries: dict[str, ModifiedFileEntry] = {}
        self._snapshots: dict[str, dict] = {}      # request_id → {uri: content}

    # ── snapshots (restoreSnapshot port) ─────────────────────────────────

    def create_snapshot(self, request_id: str,
                        resources: Optional[list] = None) -> dict:
        """Snapshot file contents at request start for undo stops."""
        snapshot: dict = {}
        for uri in resources or []:
            try:
                text = _read_file(uri)
                if text is not None:
                    snapshot[uri] = text
            except OSError:
                continue
        with self._lock:
            self._snapshots[request_id] = snapshot
        return snapshot

    def restore_snapshot(self, request_id: str) -> int:
        """Undo a whole request — write snapshots back to disk."""
        with self._lock:
            snapshot = self._snapshots.get(request_id, {})
        restored = 0
        for uri, content in snapshot.items():
            try:
                _write_file(uri, content)
                restored += 1
                with self._lock:
                    entry = self._entries.get(uri)
                    if entry is not None:
                        entry.state = EntryState.Rejected
                        entry.after = content
            except OSError as e:
                logger.warning("restore %s failed: %s", uri, e)
        return restored

    # ── streaming edits (startStreamingEdits port) ──────────────────────

    def start_streaming_edits(self, uri: str, request_id: str = "",
                              ) -> StreamingEdits:
        with self._lock:
            entry = self._entries.get(uri)
            if entry is None:
                before = None
                snapshot = self._snapshots.get(request_id, {})
                if uri in snapshot:
                    before = snapshot[uri]
                elif request_id == "":
                    before = _read_file(uri)
                entry = ModifiedFileEntry(uri=uri, before=before)
                self._entries[uri] = entry
            else:
                entry.before = entry.before or _read_file(uri)
        return StreamingEdits(entry)

    def apply_workspace_edit(self, edits: list, request_id: str = "") -> int:
        """Port of applyWorkspaceEdit — batch write + entry registration."""
        applied = 0
        for edit in edits or []:
            uri = edit.get("uri") or edit.get("path")
            if not uri:
                continue
            new_text = edit.get("newText", edit.get("content"))
            if new_text is None:
                continue
            before = _read_file(uri)
            if request_id:
                with self._lock:
                    snap = self._snapshots.setdefault(request_id, {})
                    snap.setdefault(uri, before)
            try:
                _write_file(uri, new_text)
                applied += 1
                with self._lock:
                    self._entries[uri] = ModifiedFileEntry(
                        uri=uri, before=before, after=new_text,
                        state=EntryState.Modified)
            except OSError as e:
                logger.warning("workspace edit %s failed: %s", uri, e)
        return applied

    def start_external_edits(self, resources: list,
                             request_id: str = "") -> None:
        """Mark files changed on disk directly by an agent."""
        for uri in resources or []:
            before = _read_file(uri)
            with self._lock:
                self._entries[uri] = ModifiedFileEntry(
                    uri=uri, before=before, after=before,
                    state=EntryState.Modified)

    # ── accept / reject (Keep / Undo buttons) ───────────────────────────

    def accept(self, *uris: str) -> int:
        accepted = 0
        with self._lock:
            targets = uris or tuple(self._entries)
            for uri in targets:
                entry = self._entries.get(uri)
                if entry is not None and entry.state == EntryState.Modified:
                    entry.state = EntryState.Accepted
                    accepted += 1
        return accepted

    def reject(self, *uris: str) -> int:
        """Undo per file — write the snapshot back."""
        rejected = 0
        with self._lock:
            targets = uris or tuple(self._entries)
        for uri in targets:
            with self._lock:
                entry = self._entries.get(uri)
            if entry is None or entry.before is None:
                continue
            try:
                _write_file(uri, entry.before)
                with self._lock:
                    entry.state = EntryState.Rejected
                    entry.after = entry.before
                rejected += 1
            except OSError:
                continue
        return rejected

    # ── queries ─────────────────────────────────────────────────────────

    def entries(self) -> list:
        with self._lock:
            return list(self._entries.values())

    def has_edits_in_request(self, request_id: str) -> bool:
        with self._lock:
            return bool(self._snapshots.get(request_id))

    def get_diff_for_session(self) -> list:
        return [e.to_dict() for e in self.entries()]

    def get_entry(self, uri: str) -> Optional[ModifiedFileEntry]:
        with self._lock:
            return self._entries.get(uri)

    def stop(self) -> None:
        with self._lock:
            self._snapshots.clear()


# ══════════════════════════════════════════════════════════════════════════════
# File IO helpers
# ══════════════════════════════════════════════════════════════════════════════

def _read_file(uri: str) -> Optional[str]:
    path = Path(uri)
    if not path.is_file():
        return None
    size = path.stat().st_size
    if size > MAX_SNAPSHOT_BYTES:
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _write_file(uri: str, content: str) -> None:
    Path(uri).write_text(content, encoding="utf-8")
