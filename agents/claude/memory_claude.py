# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/claude/memory_claude.py — CLAUDE.md Memory System

Ported from: Anthropic Claude Code CLI memory system (TypeScript → Python)

Claude Code's hierarchical memory system:
  - User-level: ~/.claude/CLAUDE.md (global preferences, always loaded)
  - Project-level: .claude/CLAUDE.md (project conventions, loaded per-project)
  - Local: .claude/CLAUDE.local.md (local overrides, not checked in)

Also supports MEMORY.md as an alternative filename.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

logger = logging.getLogger("codex.claude.memory")

CLAUDE_MD_FILENAME = "CLAUDE.md"
MEMORY_MD_FILENAME = "MEMORY.md"


# ══════════════════════════════════════════════════════════════════════════════
# Memory Tiers
# ══════════════════════════════════════════════════════════════════════════════

class MemoryTier(str, Enum):
    """The three tiers of Claude Code memory."""
    USER = "user"         # ~/.claude/CLAUDE.md
    PROJECT = "project"   # .claude/CLAUDE.md (project root)
    LOCAL = "local"       # .claude/CLAUDE.local.md (not checked in)


@dataclass
class MemoryEntry:
    """A single memory entry."""
    tier: MemoryTier
    path: str
    content: str = ""
    exists: bool = False
    size_bytes: int = 0
    last_modified: float = 0.0


@dataclass
class MemoryConfig:
    """Configuration for the Claude memory system."""
    enabled: bool = True
    tiers: list[MemoryTier] = field(default_factory=lambda: [
        MemoryTier.USER,
        MemoryTier.PROJECT,
        MemoryTier.LOCAL,
    ])
    max_chars_per_tier: int = 50_000        # Truncate if a tier exceeds this
    auto_save: bool = False                  # Auto-save memory on session end
    watch_for_changes: bool = True           # Reload if file changes


# ══════════════════════════════════════════════════════════════════════════════
# ClaudeMemorySystem
# ══════════════════════════════════════════════════════════════════════════════

class ClaudeMemorySystem:
    """Claude Code hierarchical memory system.

    Manages CLAUDE.md files across three tiers:
      1. User (~/.claude/CLAUDE.md) — cross-project preferences
      2. Project (.claude/CLAUDE.md) — project-specific conventions
      3. Local (.claude/CLAUDE.local.md) — personal overrides

    Usage:
        memory = ClaudeMemorySystem(workspace_root="/path/to/project")
        content = memory.load_all()  # Merged CLAUDE.md content
        memory.save_tier(MemoryTier.PROJECT, "# Project Notes\n...")
    """

    def __init__(
        self,
        workspace_root: str = "",
        config: Optional[MemoryConfig] = None,
    ):
        self._workspace_root = workspace_root
        self.config = config or MemoryConfig()
        self._entries: dict[MemoryTier, MemoryEntry] = {}
        self._loaded: bool = False
        self._content_hash: str = ""

    # ── Path resolution ──────────────────────────────────────────────

    @property
    def user_claude_dir(self) -> str:
        """User-level .claude directory."""
        home = os.path.expanduser("~")
        return os.path.join(home, ".claude")

    @property
    def project_claude_dir(self) -> str:
        """Project-level .claude directory."""
        if not self._workspace_root:
            return ""
        return os.path.join(self._workspace_root, ".claude")

    def _resolve_path(self, tier: MemoryTier) -> str:
        """Resolve the file path for a memory tier."""
        if tier == MemoryTier.USER:
            return os.path.join(self.user_claude_dir, CLAUDE_MD_FILENAME)
        elif tier == MemoryTier.LOCAL:
            return os.path.join(self.project_claude_dir, f"CLAUDE.local.md")
        else:  # PROJECT
            # Check both CLAUDE.md and MEMORY.md
            claude_path = os.path.join(self.project_claude_dir, CLAUDE_MD_FILENAME)
            memory_path = os.path.join(self.project_claude_dir, MEMORY_MD_FILENAME)
            # Also check workspace root for CLAUDE.md
            root_claude = os.path.join(self._workspace_root, CLAUDE_MD_FILENAME) if self._workspace_root else ""
            root_memory = os.path.join(self._workspace_root, MEMORY_MD_FILENAME) if self._workspace_root else ""

            # Prefer .claude/CLAUDE.md, then MEMORY.md, then root CLAUDE.md
            for p in [claude_path, memory_path, root_claude, root_memory]:
                if p and os.path.isfile(p):
                    return p
            return claude_path  # Default even if not exists

    # ── Loading ───────────────────────────────────────────────────────

    def load_all(self) -> str:
        """Load all memory tiers and return merged content.

        Returns:
            Merged CLAUDE.md content from all tiers, separated by headers.
        """
        if not self.config.enabled:
            return ""

        self._entries.clear()
        sections: list[str] = []

        for tier in self.config.tiers:
            entry = self._load_tier(tier)
            self._entries[tier] = entry
            if entry.exists and entry.content.strip():
                header = f"<!-- {tier.value.upper()} CLAUDE.md -->"
                sections.append(f"{header}\n{entry.content.strip()}")

        self._loaded = True
        result = "\n\n".join(sections)
        self._content_hash = str(hash(result))
        return result

    def load_tier(self, tier: MemoryTier) -> str:
        """Load a single memory tier."""
        entry = self._load_tier(tier)
        self._entries[tier] = entry
        return entry.content if entry.exists else ""

    def _load_tier(self, tier: MemoryTier) -> MemoryEntry:
        """Load a single memory tier from disk."""
        path = self._resolve_path(tier)
        entry = MemoryEntry(tier=tier, path=path)

        if not path or not os.path.isfile(path):
            return entry

        try:
            stat = os.stat(path)
            entry.size_bytes = stat.st_size
            entry.last_modified = stat.st_mtime

            with open(path, "r", encoding="utf-8") as f:
                content = f.read()

            # Truncate if too large
            if len(content) > self.config.max_chars_per_tier:
                logger.warning(
                    f"Truncating {tier.value} CLAUDE.md: "
                    f"{len(content)} chars > {self.config.max_chars_per_tier}")
                content = content[:self.config.max_chars_per_tier]
                content += "\n\n...[truncated — file too large]"

            entry.content = content
            entry.exists = True
            logger.debug(f"Loaded {tier.value} CLAUDE.md: {len(content)} chars from {path}")
        except (OSError, UnicodeDecodeError) as e:
            logger.error(f"Failed to load {tier.value} CLAUDE.md: {e}")

        return entry

    # ── Saving ────────────────────────────────────────────────────────

    def save_tier(self, tier: MemoryTier, content: str) -> bool:
        """Save content to a memory tier.

        Args:
            tier: Which tier to save to.
            content: Content to write.

        Returns:
            True if save succeeded.
        """
        path = self._resolve_path(tier)
        if not path:
            logger.error(f"Cannot resolve path for tier {tier.value}")
            return False

        try:
            # Create directory if needed
            os.makedirs(os.path.dirname(path), exist_ok=True)

            with open(path, "w", encoding="utf-8") as f:
                f.write(content)

            # Update entry
            entry = MemoryEntry(
                tier=tier, path=path, content=content,
                exists=True, size_bytes=len(content.encode("utf-8")),
                last_modified=os.path.getmtime(path),
            )
            self._entries[tier] = entry
            logger.info(f"Saved {tier.value} CLAUDE.md: {len(content)} chars to {path}")
            return True
        except OSError as e:
            logger.error(f"Failed to save {tier.value} CLAUDE.md: {e}")
            return False

    def append_to_tier(self, tier: MemoryTier, text: str) -> bool:
        """Append text to a memory tier."""
        existing = self.load_tier(tier) if tier in self._entries else ""
        new_content = existing + "\n\n" + text if existing.strip() else text
        return self.save_tier(tier, new_content)

    # ── Querying ──────────────────────────────────────────────────────

    def get_entry(self, tier: MemoryTier) -> Optional[MemoryEntry]:
        """Get a memory entry by tier."""
        if tier not in self._entries:
            self._load_tier(tier)
        return self._entries.get(tier)

    def has_changed(self) -> bool:
        """Check if any tier has changed on disk since last load."""
        if not self._loaded:
            return True
        new_hash = str(hash(self.load_all()))
        return new_hash != self._content_hash

    def get_summary(self) -> dict:
        """Get a summary of memory state."""
        tiers_info = {}
        for tier, entry in self._entries.items():
            tiers_info[tier.value] = {
                "exists": entry.exists,
                "path": entry.path,
                "size_chars": len(entry.content),
                "size_bytes": entry.size_bytes,
            }
        return {
            "enabled": self.config.enabled,
            "tiers_loaded": [t.value for t in self.config.tiers],
            "tiers": tiers_info,
        }

    # ── Management ────────────────────────────────────────────────────

    def reset(self) -> None:
        """Clear loaded memory (doesn't delete files)."""
        self._entries.clear()
        self._loaded = False
        self._content_hash = ""


# ══════════════════════════════════════════════════════════════════════════════
# Convenience functions
# ══════════════════════════════════════════════════════════════════════════════

def load_claude_md(workspace_root: str, tiers: list[str] = None) -> str:
    """Load CLAUDE.md content from workspace.

    Args:
        workspace_root: Root directory of the project.
        tiers: List of tier names to load (user, project, local).

    Returns:
        Merged CLAUDE.md content.
    """
    memory_tiers = []
    if tiers:
        for t in tiers:
            try:
                memory_tiers.append(MemoryTier(t))
            except ValueError:
                pass
    if not memory_tiers:
        memory_tiers = [MemoryTier.USER, MemoryTier.PROJECT, MemoryTier.LOCAL]

    config = MemoryConfig(tiers=memory_tiers)
    memory = ClaudeMemorySystem(workspace_root=workspace_root, config=config)
    return memory.load_all()


def save_claude_md(workspace_root: str, content: str, tier: str = "project") -> bool:
    """Save content to a CLAUDE.md tier.

    Args:
        workspace_root: Root directory of the project.
        content: Content to save.
        tier: Which tier (user, project, local).

    Returns:
        True if save succeeded.
    """
    try:
        memory_tier = MemoryTier(tier)
    except ValueError:
        memory_tier = MemoryTier.PROJECT

    memory = ClaudeMemorySystem(workspace_root=workspace_root)
    return memory.save_tier(memory_tier, content)
