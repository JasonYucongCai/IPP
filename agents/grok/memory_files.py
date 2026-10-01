# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/memory_files.py — Cross-session memory files (Rust port)

Port of grok-build-main/crates/codegen/xai-grok-memory/ (the Markdown
file layer; the sqlite-vec embedding index is out of scope):

  • ~/.grok/memory/MEMORY.md            — global memory
  • ~/.grok/memory/{slug}-{hash8}/MEMORY.md — per-workspace memory
    (slug = sanitized cwd name, hash8 = blake3(cwd)[..8])
  • observations — append-only noted facts
  • flush_before_compaction — model-written summary of the session
    appended to workspace memory before a compaction turn
  • memory_search / memory_get tool support (keyword search + full read)
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("codex.memory_files")


def workspace_slug(cwd: str) -> str:
    name = Path(cwd).name or "root"
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", name).strip("-").lower()
    return slug or "root"


def workspace_hash(cwd: str) -> str:
    """blake3(cwd)[..8] stand-in (sha256 — blake3 is not stdlib)."""
    digest = hashlib.sha256(str(cwd).encode("utf-8")).hexdigest()
    return digest[:8]


def memory_home(grok_home: str = "") -> Path:
    base = Path(grok_home) if grok_home else \
        Path(os.environ.get("GROK_HOME", Path.home() / ".grok"))
    return base / "memory"


@dataclass
class Observation:
    """One appended memory fact."""
    content: str
    at: float = field(default_factory=time.time)
    source: str = "agent"

    def to_line(self) -> str:
        return f"- {self.content.strip()}"


class WorkspaceMemory:
    """The per-workspace MEMORY.md file."""

    def __init__(self, cwd: str, grok_home: str = ""):
        self.cwd = str(cwd)
        self.home = memory_home(grok_home)
        slug = workspace_slug(self.cwd)
        h = workspace_hash(self.cwd)
        self.workspace_dir = self.home / f"{slug}-{h}"
        self.path = self.workspace_dir / "MEMORY.md"
        self.global_path = self.home / "MEMORY.md"
        self._lock = threading.Lock()

    # ── read ───────────────────────────────────────────────────────────

    def read(self) -> str:
        try:
            return self.path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def read_global(self) -> str:
        try:
            return self.global_path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def memory_context(self) -> str:
        """The <memory-context> injection block (Rust memory-injection tag)."""
        workspace = self.read().strip()
        global_mem = self.read_global().strip()
        if not workspace and not global_mem:
            return ""
        parts = ["<memory-context>"]
        if workspace:
            parts.append(f"# Workspace memory\n{workspace}")
        if global_mem:
            parts.append(f"# Global memory\n{global_mem}")
        parts.append("</memory-context>")
        return "\n\n".join(parts)

    # ── write ──────────────────────────────────────────────────────────

    def _ensure_dir(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)

    def append_observation(self, content: str,
                           global_: bool = False) -> bool:
        """Append one observation line (append-only)."""
        if not content or not content.strip():
            return False
        observation = Observation(content=content)
        target = self.global_path if global_ else self.path
        try:
            with self._lock:
                self._ensure_dir(target)
                with open(target, "a", encoding="utf-8") as f:
                    f.write(observation.to_line() + "\n")
            return True
        except OSError as e:
            logger.warning("memory append failed: %s", e)
            return False

    def flush_before_compaction(self, summary: str) -> bool:
        """The memory-flush turn: model-written session summary stored
        to workspace memory before a compaction."""
        return self.append_observation(
            f"[session summary] {summary}", global_=False)

    # ── search (memory_search / memory_get tools) ──────────────────────

    def search(self, query: str, top_k: int = 5) -> list:
        """Keyword search over workspace + global memory lines."""
        results: list = []
        tokens = [t.lower() for t in query.split() if len(t) > 2]
        if not tokens:
            return results
        for label, text in (("workspace", self.read()),
                            ("global", self.read_global())):
            for line in text.splitlines():
                lowered = line.lower()
                if any(t in lowered for t in tokens):
                    results.append({"scope": label, "line": line.strip(),
                                    "score": sum(1 for t in tokens
                                                 if t in lowered)})
        results.sort(key=lambda r: -r["score"])
        return results[:top_k]

    def get(self, scope: str = "workspace") -> str:
        return self.read() if scope == "workspace" else self.read_global()

    def stats(self) -> dict:
        return {"workspace_path": str(self.path),
                "global_path": str(self.global_path),
                "workspace_chars": len(self.read()),
                "global_chars": len(self.read_global())}
