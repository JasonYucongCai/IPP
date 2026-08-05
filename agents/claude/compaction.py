# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/claude/compaction.py — Claude Code Context Compaction

Ported from: Anthropic Claude Code CLI context management (TypeScript → Python)

Claude Code's compaction strategy:
  - Threshold-based compaction when context exceeds limits
  - Summarize old messages, keep recent tail
  - Quality gates on summaries
  - Tool-result truncation for old calls
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

logger = logging.getLogger("codex.claude.compaction")


# ══════════════════════════════════════════════════════════════════════════════
# Compaction Types
# ══════════════════════════════════════════════════════════════════════════════

class CompactionStyle(Enum):
    """Compaction strategies."""
    FULL_REPLACE = "full_replace"
    TAIL_KEEP = "tail_keep"


class CompactionRole(Enum):
    """Roles in compaction."""
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass
class CompactionItem:
    """A single message in the compaction pipeline."""
    role: CompactionRole
    content: str
    tool_name: Optional[str] = None
    tool_call_id: Optional[str] = None
    index: int = 0

    @classmethod
    def from_message(cls, msg: dict, index: int = 0) -> "CompactionItem":
        role_str = msg.get("role", "user")
        try:
            role = CompactionRole(role_str)
        except ValueError:
            role = CompactionRole.USER
        return cls(
            role=role,
            content=str(msg.get("content", "")),
            tool_name=msg.get("name"),
            tool_call_id=msg.get("tool_call_id"),
            index=index,
        )


# ══════════════════════════════════════════════════════════════════════════════
# Compaction Policy
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ClaudeCompactionPolicy:
    """Policy for Claude Code context compaction."""
    enabled: bool = True
    style: CompactionStyle = CompactionStyle.TAIL_KEEP
    threshold_chars: int = 150_000            # Compact above this
    threshold_pct: int = 85                   # Compact when context is 85% full
    keep_recent_messages: int = 15            # Keep last N messages in tail
    truncate_tool_chars: int = 300            # Truncate old tool results
    max_context_chars: int = 750_000          # Estimated max context
    degenerate_min_chars: int = 20            # Quality gate: min summary length
    degenerate_max_ratio: float = 0.01        # Summary < 1% of original = bad

    @classmethod
    def default_claude(cls) -> "ClaudeCompactionPolicy":
        return cls(enabled=True, style=CompactionStyle.TAIL_KEEP)

    @classmethod
    def aggressive(cls) -> "ClaudeCompactionPolicy":
        return cls(
            enabled=True,
            threshold_chars=80_000,
            keep_recent_messages=8,
        )

    @classmethod
    def disabled(cls) -> "ClaudeCompactionPolicy":
        return cls(enabled=False)


# ══════════════════════════════════════════════════════════════════════════════
# ClaudeCompactionEngine
# ══════════════════════════════════════════════════════════════════════════════

class ClaudeCompactionEngine:
    """Claude Code context compaction engine.

    Strategy: Tail-keep compaction
      1. Calculate total context size
      2. If over threshold, summarize older messages
      3. Keep recent tail intact
      4. Truncate old tool results
    """

    COMPACTION_PROMPT = """Summarize the following conversation between an AI agent and a user.
Be concise but preserve ALL important information:
- Decisions made and their rationale
- Files created, modified, or deleted (with paths)
- Errors encountered and how they were resolved
- User instructions and preferences
- Incomplete tasks or follow-up items
- Key code patterns or architectures discussed

## Conversation:
{conversation}

## Summary:"""

    def __init__(self, policy: Optional[ClaudeCompactionPolicy] = None):
        self.policy = policy or ClaudeCompactionPolicy.default_claude()
        self._llm_provider: Any = None
        self._compaction_count: int = 0
        self._total_chars_saved: int = 0

    def set_llm(self, provider: Any) -> None:
        """Set the LLM provider for summarization."""
        self._llm_provider = provider

    # ── Detection ─────────────────────────────────────────────────────

    def needs_compaction(self, messages: list[dict]) -> bool:
        """Check if messages need compaction."""
        if not self.policy.enabled:
            return False

        total = sum(len(str(m.get("content", ""))) for m in messages)
        threshold = min(
            self.policy.threshold_chars,
            int(self.policy.max_context_chars * self.policy.threshold_pct / 100),
        )
        return total > threshold

    # ── Compaction ────────────────────────────────────────────────────

    def compact(self, messages: list[dict]) -> list[dict]:
        """Compact the message list.

        Strategy:
          1. Separate system messages (always keep first system message)
          2. Summarize older user/assistant/tool messages
          3. Keep recent tail intact
          4. Truncate old tool results

        Returns:
            Compacted message list.
        """
        if not messages or not self.policy.enabled:
            return messages

        # ── Find system messages ─────────────────────────────────────
        system_msgs = [m for m in messages if m.get("role") == "system"]
        non_system = [m for m in messages if m.get("role") != "system"]

        if len(non_system) <= self.policy.keep_recent_messages:
            return messages  # Not enough to compact

        # ── Split: old messages to summarize, recent to keep ─────────
        split_idx = len(non_system) - self.policy.keep_recent_messages
        old_msgs = non_system[:split_idx]
        recent_msgs = non_system[split_idx:]

        # ── Build conversation text for summarization ────────────────
        conv_parts = []
        for msg in old_msgs:
            role = msg.get("role", "user")
            content = str(msg.get("content", ""))
            if role == "tool":
                tool_name = msg.get("name", "")
                content = self._truncate_tool_result(content)
                conv_parts.append(f"[Tool: {tool_name}] {content}")
            elif role == "assistant" and msg.get("tool_calls"):
                # Assistant with tool calls — include tool call info
                tc_names = [tc.get("function", {}).get("name", "?")
                           for tc in msg.get("tool_calls", [])]
                conv_parts.append(f"[Assistant calling: {', '.join(tc_names)}]")
            else:
                conv_parts.append(f"[{role.title()}] {content}")

        conversation_text = "\n".join(conv_parts)

        # ── Summarize using LLM ──────────────────────────────────────
        summary = self._summarize(conversation_text)

        if not summary:
            # Fallback: just truncate old messages
            old_truncated = []
            for msg in old_msgs:
                content = str(msg.get("content", ""))
                if msg.get("role") == "tool":
                    content = self._truncate_tool_result(content)
                old_truncated.append({**msg, "content": content})
            return system_msgs + old_truncated[-5:] + recent_msgs

        # ── Build compacted message list ─────────────────────────────
        compacted = list(system_msgs)

        # Keep first system message, add summary as a system message
        summary_msg = {
            "role": "system",
            "content": (
                f"[Context Summary — {len(old_msgs)} earlier messages summarized]\n"
                f"{summary}"
            ),
        }
        compacted.append(summary_msg)

        # Truncate old tool results in recent messages too
        truncated_recent = []
        for msg in recent_msgs:
            if msg.get("role") == "tool":
                content = self._truncate_tool_result(str(msg.get("content", "")))
                truncated_recent.append({**msg, "content": content})
            else:
                truncated_recent.append(msg)

        compacted.extend(truncated_recent)

        self._compaction_count += 1
        chars_before = sum(len(str(m.get("content", ""))) for m in messages)
        chars_after = sum(len(str(m.get("content", ""))) for m in compacted)
        self._total_chars_saved += (chars_before - chars_after)

        logger.info(
            f"Compaction #{self._compaction_count}: "
            f"{chars_before:,} → {chars_after:,} chars "
            f"(saved {chars_before - chars_after:,})"
        )

        return compacted

    # ── Internal helpers ──────────────────────────────────────────────

    def _summarize(self, conversation_text: str) -> str:
        """Use LLM to summarize conversation."""
        if not self._llm_provider or not conversation_text.strip():
            return ""

        # Quality gate: don't summarize if too small
        if len(conversation_text) < self.policy.degenerate_min_chars:
            return ""

        prompt = self.COMPACTION_PROMPT.format(conversation=conversation_text)

        try:
            response = self._llm_provider.create_completion(
                messages=[
                    {"role": "system", "content": "You are a conversation summarizer. Be concise and factual."},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.1,
                max_tokens=2000,
            )
            summary = response.choices[0].message.content or ""

            # Quality gate: summary too short or too small relative to input
            if len(summary) < self.policy.degenerate_min_chars:
                logger.warning("Summary too short, discarding")
                return ""
            if len(summary) < len(conversation_text) * self.policy.degenerate_max_ratio:
                logger.warning("Summary degenerate (too small ratio), discarding")
                return ""

            return summary.strip()
        except Exception as e:
            logger.error(f"Compaction summarization failed: {e}")
            return ""

    def _truncate_tool_result(self, content: str) -> str:
        """Truncate a tool result for context efficiency."""
        if len(content) <= self.policy.truncate_tool_chars:
            return content
        return content[:self.policy.truncate_tool_chars] + "...[truncated]"

    # ── Management ────────────────────────────────────────────────────

    def reset(self) -> None:
        """Reset compaction state."""
        self._compaction_count = 0
        self._total_chars_saved = 0

    def get_stats(self) -> dict:
        """Get compaction statistics."""
        return {
            "compaction_count": self._compaction_count,
            "total_chars_saved": self._total_chars_saved,
            "policy": {
                "enabled": self.policy.enabled,
                "style": self.policy.style.value,
                "threshold_chars": self.policy.threshold_chars,
                "keep_recent": self.policy.keep_recent_messages,
            },
        }
