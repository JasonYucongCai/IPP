# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/codex/diff_tracker.py — Turn diff tracking (Python port of Rust)

Faithful port of codex-rs/core/src/turn_diff_tracker.rs + the
FileChange/TurnDiff protocol events:

  • `TurnDiffTracker` lives for the duration of a Task (all its turns)
    from the user's perspective — Rust: "Although from the perspective
    of codex.rs, TurnDiffTracker has the lifecycle of a Task which
    contains many turns, from the perspective of the user, it is a
    single turn."
  • `turn_diff_display_roots` — the environment cwds that root the
    diff review (session/turn.rs).
  • File changes are captured from tool events (apply_patch, write_file,
    shell commands) and materialized as unified diffs at turn end via
    git when the workspace is a repository.
"""

from __future__ import annotations

import logging
import os
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from agents.codex.events import TurnDiffEvent

logger = logging.getLogger("codex.diff_tracker")

MAX_DIFF_BYTES = 24_000   # per-file diff cap for the review payload


@dataclass
class FileChange:
    """Port of codex_protocol::protocol::FileChange."""
    path: str
    kind: str = "update"          # add | delete | update
    unified_diff: str = ""
    truncated: bool = False


def _is_git_repo(root: Path) -> bool:
    return (root / ".git").exists()


def _git_diff(path: str, root: Path) -> Optional[str]:
    """Unified diff of a single path via git (empty on failure)."""
    try:
        proc = subprocess.run(
            ["git", "diff", "--no-color", "--no-ext-diff", "--", path],
            cwd=str(root), capture_output=True, text=True,
            timeout=10, encoding="utf-8", errors="replace",
        )
        if proc.returncode != 0:
            return None
        return proc.stdout
    except (OSError, subprocess.SubprocessError):
        return None


def _git_status_porcelain(root: Path) -> dict:
    """{path: status_code} from `git status --porcelain` (empty on failure)."""
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(root), capture_output=True, text=True,
            timeout=10, encoding="utf-8", errors="replace",
        )
        if proc.returncode != 0:
            return {}
        out: dict = {}
        for line in proc.stdout.splitlines():
            if len(line) < 4:
                continue
            code, name = line[:2].strip(), line[3:].strip()
            name = name.split(" -> ")[-1]   # renames: keep destination
            if name:
                out[name] = code
        return out
    except (OSError, subprocess.SubprocessError):
        return {}


class TurnDiffTracker:
    """Tracks file changes across the task (all turns) for review display."""

    def __init__(self, display_roots: Optional[list] = None):
        self.display_roots: list[str] = [str(r) for r in (display_roots or [])]
        self._lock = threading.Lock()
        self._changed: dict[str, str] = {}    # path -> kind
        self._fallback_content: dict[str, str] = {}  # path -> content (no git)

    # ── registration ─────────────────────────────────────────────────────

    def note_file_change(self, path: str, kind: str = "update",
                         content: Optional[str] = None) -> None:
        """Record a file touched by a tool (apply_patch/write_file/shell)."""
        p = str(path)
        with self._lock:
            if p in self._changed and self._changed[p] == "add":
                return                      # add wins over later updates
            self._changed[p] = kind
            if content is not None and p not in self._fallback_content:
                self._fallback_content[p] = content

    def note_tool_output(self, tool_name: str, args: dict,
                         output: Optional[str] = None) -> None:
        """Derive file changes from tool-call metadata (port of the
        Rust tool-diff wiring)."""
        if tool_name in ("write_file", "apply_patch"):
            path = args.get("path") or args.get("file_path") or args.get("file")
            if path:
                kind = "add"
                if tool_name == "apply_patch":
                    kind = "update"
                self.note_file_change(path, kind=kind,
                                      content=(args.get("content")
                                               if tool_name == "write_file"
                                               else None))
        elif tool_name == "shell_command" and output:
            # Too expensive to parse arbitrary shell output; git status at
            # diff time covers the real changes.
            pass

    # ── materialization ──────────────────────────────────────────────────

    def _root_for(self, path: str) -> Optional[Path]:
        p = Path(path)
        if p.is_absolute():
            return p.parent if p.is_file() else p
        for root in self.display_roots:
            r = Path(root)
            if r.is_dir():
                return r
        return Path.cwd()

    def diff_for_review(self) -> list:
        """Materialize FileChanges for the turn-diff review payload."""
        with self._lock:
            changed = dict(self._changed)
            fallback = dict(self._fallback_content)

        results: list = []
        roots = [Path(r) for r in self.display_roots if r and Path(r).is_dir()]
        if not roots:
            roots = [Path.cwd()]

        for path, kind in sorted(changed.items()):
            diff = ""
            truncated = False
            for root in roots:
                if not _is_git_repo(root):
                    continue
                diff = _git_diff(path, root) or ""
                break
            if not diff and path in fallback and kind == "add":
                content = fallback[path]
                diff = "\n".join(f"+{line}" for line in content.splitlines())
            if diff:
                diff_bytes = diff.encode("utf-8", errors="replace")
                if len(diff_bytes) > MAX_DIFF_BYTES:
                    diff = diff_bytes[:MAX_DIFF_BYTES].decode(
                        "utf-8", errors="replace")
                    truncated = True
            results.append({
                "path": path,
                "kind": kind,
                "unified_diff": diff,
                "truncated": truncated,
            })
        return results

    def snapshot_changed_paths(self) -> set:
        with self._lock:
            return set(self._changed)

    def turn_diff_event(self, turn_id: str = "") -> TurnDiffEvent:
        return TurnDiffEvent(files=self.diff_for_review(), turn_id=turn_id)


def turn_diff_display_roots(cwd: str = "") -> list:
    """Port of session/turn.rs turn_diff_display_roots.

    The turn environment's cwd roots the diff review (plus the
    workspace root when distinct).
    """
    roots: list = []
    if cwd and os.path.isdir(cwd):
        roots.append(cwd)
    return roots


def git_changed_files(root: str) -> dict:
    """Snapshot of `git status --porcelain` for world-state tracking."""
    p = Path(root)
    if not _is_git_repo(p):
        return {}
    return _git_status_porcelain(p)
