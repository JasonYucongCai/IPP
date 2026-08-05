# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
chat_history/context_manager.py — Context & Token Management

Copilot equivalents: ContextSummarizer + token counting + background compaction

Manages:
  - Token-accurate budget tracking (using tiktoken if available)
  - Intelligent context compaction with AI summarization
  - Session state persistence
  - Workspace context (git branch, recent files, etc.)
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import time
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger("codex.context")


@dataclass
class WorkspaceSnapshot:
    """Snapshot of workspace state for context injection."""
    root: str = ""
    current_branch: str = ""
    git_status: str = ""
    recent_files: list[str] = field(default_factory=list)
    open_files: list[str] = field(default_factory=list)
    terminal_output: str = ""
    last_command: str = ""
    errors: list[str] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)


class ContextManager:
    """Manages context window: token counting, compaction, workspace state.

    Usage:
        ctx = ContextManager(max_tokens=1_000_000)
        if ctx.needs_compaction(messages):
            messages = ctx.compact(messages)
    """

    CHARS_PER_TOKEN = 4
    DEFAULT_MAX_TOKENS = 1_000_000
    COMPACT_THRESHOLD_RATIO = 0.75
    CRITICAL_THRESHOLD_RATIO = 0.90

    def __init__(self, max_tokens: int = DEFAULT_MAX_TOKENS, workspace_root: str = ""):
        self.max_tokens = max_tokens
        self.workspace_root = workspace_root
        self._tiktoken_available = False
        self._encoding = None

        # Try to load tiktoken
        try:
            import tiktoken
            self._encoding = tiktoken.get_encoding("cl100k_base")
            self._tiktoken_available = True
            logger.debug("tiktoken loaded for accurate token counting")
        except ImportError:
            logger.debug("tiktoken not available, using char-based estimation")

    # ── Token Counting ──────────────────────────────────────────

    def count_tokens(self, text: str) -> int:
        """Count tokens in text. Uses tiktoken if available, else estimates."""
        if self._tiktoken_available and self._encoding:
            try:
                return len(self._encoding.encode(text))
            except Exception:
                pass
        return len(text) // self.CHARS_PER_TOKEN

    def count_message_tokens(self, messages: list[dict]) -> int:
        """Count total tokens in a message list."""
        total = 0
        for m in messages:
            content = str(m.get("content", ""))
            total += self.count_tokens(content)
            # Add overhead for message structure (~4 tokens per message)
            total += 4
        return total

    def context_remaining(self, messages: list[dict]) -> int:
        """Estimate remaining tokens in the context window."""
        used = self.count_message_tokens(messages)
        return max(0, self.max_tokens - used)

    def context_ratio(self, messages: list[dict]) -> float:
        """Return the ratio of context used (0.0 to 1.0)."""
        used = self.count_message_tokens(messages)
        if self.max_tokens == 0:
            return 1.0
        return min(1.0, used / self.max_tokens)

    # ── Compaction ──────────────────────────────────────────────

    def needs_compaction(self, messages: list[dict]) -> bool:
        """Check if messages need compaction."""
        return self.context_ratio(messages) > self.COMPACT_THRESHOLD_RATIO

    def needs_critical_compaction(self, messages: list[dict]) -> bool:
        """Check if critical compaction is needed."""
        return self.context_ratio(messages) > self.CRITICAL_THRESHOLD_RATIO

    def compact(self, messages: list[dict], keep_recent: int = 12) -> list[dict]:
        """Compact messages to reduce context usage.

        Strategy:
        1. Truncate old tool results to 300 chars
        2. Remove old tool-result pairs beyond the keep window
        3. Keep system prompt + N most recent messages
        """
        if len(messages) <= keep_recent:
            return messages

        # Truncate old tool results
        for m in messages[:-keep_recent]:
            if m.get("role") == "tool":
                content = str(m.get("content", ""))
                if len(content) > 300:
                    m["content"] = content[:300] + "..."

        # Keep system prompt + recent messages
        compacted = list(messages)
        system_msg = compacted[0] if compacted and compacted[0].get("role") == "system" else None

        if system_msg:
            compacted = [system_msg] + compacted[-(keep_recent - 1):]
        else:
            compacted = compacted[-keep_recent:]

        # Add compaction note
        if len(compacted) < len(messages):
            note = {
                "role": "system",
                "content": f"[Context compacted: {len(messages)} → {len(compacted)} messages "
                f"({self.count_message_tokens(compacted)} tokens remaining)]"
            }
            compacted.insert(1 if system_msg else 0, note)

        logger.info(f"Compacted: {len(messages)} → {len(compacted)} messages "
                     f"({self.count_message_tokens(messages)} → {self.count_message_tokens(compacted)} tokens)")
        return compacted

    # ── Workspace Context ───────────────────────────────────────

    def snapshot(self) -> WorkspaceSnapshot:
        """Capture current workspace state for context injection."""
        snap = WorkspaceSnapshot(root=self.workspace_root)

        # Git info
        if self.workspace_root:
            snap.current_branch = self._git("rev-parse --abbrev-ref HEAD")
            snap.git_status = self._git("status --short")[:500]
            snap.last_command = self._last_command()

        snap.timestamp = time.time()
        return snap

    def snapshot_to_context(self, snap: WorkspaceSnapshot) -> str:
        """Convert a workspace snapshot to context text."""
        parts = []
        if snap.root:
            parts.append(f"Workspace: {snap.root}")
        if snap.current_branch:
            parts.append(f"Git branch: {snap.current_branch}")
        if snap.git_status:
            parts.append(f"Git status:\n{snap.git_status}")
        return "\n".join(parts)

    def _git(self, args: str) -> str:
        """Run a git command in the workspace root."""
        if not self.workspace_root:
            return ""
        try:
            result = subprocess.run(
                f"git {args}",
                shell=True, cwd=self.workspace_root,
                capture_output=True, text=True, timeout=5,
            )
            return result.stdout.strip()
        except Exception:
            return ""

    def _last_command(self) -> str:
        """Get the last terminal command (platform-specific)."""
        try:
            if os.name == "nt":
                # PowerShell history
                result = subprocess.run(
                    "powershell -c \"(Get-History -Count 1).CommandLine\"",
                    shell=True, capture_output=True, text=True, timeout=3,
                )
                return result.stdout.strip()
        except Exception:
            pass
        return ""


# ── Session state persistence ────────────────────────────────────────


class SessionState:
    """Persistent session state stored alongside conversation history."""

    STATE_FILE = "chat_history/.codex/session_state.json"

    def __init__(self, session_id: str = ""):
        self.session_id = session_id or f"session_{int(time.time())}"
        self.created_at: float = time.time()
        self.updated_at: float = time.time()
        self.mode: str = "agent"
        self.model_id: str = ""
        self.message_count: int = 0
        self.total_tokens: int = 0
        self.tool_calls: int = 0
        self.metadata: dict[str, Any] = {}

    def save(self) -> None:
        """Persist session state to disk."""
        self.updated_at = time.time()
        data = {
            "session_id": self.session_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "mode": self.mode,
            "model_id": self.model_id,
            "message_count": self.message_count,
            "total_tokens": self.total_tokens,
            "tool_calls": self.tool_calls,
            "metadata": self.metadata,
        }
        os.makedirs(os.path.dirname(self.STATE_FILE), exist_ok=True)
        with open(self.STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    @classmethod
    def load(cls) -> "SessionState":
        """Load persisted session state."""
        if not os.path.exists(cls.STATE_FILE):
            return cls()
        try:
            with open(cls.STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            state = cls(data.get("session_id", ""))
            state.created_at = data.get("created_at", time.time())
            state.updated_at = data.get("updated_at", time.time())
            state.mode = data.get("mode", "agent")
            state.model_id = data.get("model_id", "")
            state.message_count = data.get("message_count", 0)
            state.total_tokens = data.get("total_tokens", 0)
            state.tool_calls = data.get("tool_calls", 0)
            state.metadata = data.get("metadata", {})
            return state
        except Exception:
            return cls()
