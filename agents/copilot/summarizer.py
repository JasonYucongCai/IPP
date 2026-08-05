# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/copilot/summarizer.py — Context Summarization & Compaction

Copilot equivalents: backgroundSummarizer.ts, SummarizedConversationHistory.tsx,
                     compactionEndpoint.ts

Handles context window management:
  - Summarization: AI-powered compression of earlier conversation turns
  - Compaction: Emergency context reduction when the window is full
  - Token counting: Approximates token count for budget tracking
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger("codex.summarizer")


@dataclass
class SummarizerState:
    """State of a summarization operation."""
    IDLE = "idle"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class SummaryResult:
    """Result of a summarization operation."""
    summary_text: str = ""
    original_message_count: int = 0
    summarized_message_count: int = 0
    tokens_before: int = 0
    tokens_after: int = 0
    compression_ratio: float = 0.0  # after / before
    state: str = SummarizerState.IDLE
    error: Optional[str] = None


class ContextSummarizer:
    """Manages context window via summarization and compaction.

    Two strategies:
    1. BACKGROUND summarization (pre-computed, Copilot-style):
       - When context exceeds COMPACT_THRESHOLD, summarize earlier turns
       - Uses a small model to generate a summary
       - Subsequent turns use the summary + recent messages

    2. EMERGENCY compaction (inline):
       - When context is critically full, truncate old tool results
       - Fallback: keep only the most recent N messages

    Usage:
        summ = ContextSummarizer(threshold=0.75)
        if summ.needs_compaction(messages):
            messages = summ.compact(messages)
    """

    COMPACT_THRESHOLD = 150_000          # Chars at which we start compacting
    CRITICAL_THRESHOLD = 800_000         # Chars at which we force emergency compaction
    TRUNCATE_TOOL_CHARS = 300            # Max chars for old tool results
    KEEP_RECENT_MESSAGES = 15            # Messages to keep during emergency compaction
    CHARS_PER_TOKEN = 4                  # Rough estimate

    def __init__(self, threshold: Optional[int] = None):
        self.threshold = threshold or self.COMPACT_THRESHOLD
        self._last_summary: Optional[SummaryResult] = None
        self._bg_state = SummarizerState.IDLE
        self._llm_provider = None  # Set by engine for AI summarization

    # ── Detection ──────────────────────────────────────────────

    def needs_compaction(self, messages: list[dict]) -> bool:
        """Check if the messages need compaction."""
        total_chars = sum(len(str(m.get("content", ""))) for m in messages)
        return total_chars > self.threshold

    def needs_emergency_compaction(self, messages: list[dict]) -> bool:
        """Check if emergency compaction is needed."""
        total_chars = sum(len(str(m.get("content", ""))) for m in messages)
        return total_chars > self.CRITICAL_THRESHOLD

    def context_remaining(self, messages: list[dict], max_tokens: int = 1_000_000) -> int:
        """Estimate remaining tokens in the context window."""
        total_chars = sum(len(str(m.get("content", ""))) for m in messages)
        used_tokens = total_chars // self.CHARS_PER_TOKEN
        return max(0, max_tokens - used_tokens)

    def context_ratio(self, messages: list[dict], max_tokens: int = 1_000_000) -> float:
        """Return the ratio of context used (0.0 to 1.0)."""
        total_chars = sum(len(str(m.get("content", ""))) for m in messages)
        if max_tokens == 0:
            return 1.0
        return (total_chars // self.CHARS_PER_TOKEN) / max_tokens

    # ── Compaction ─────────────────────────────────────────────

    def compact(self, messages: list[dict], keep_last: int = None) -> list[dict]:
        """Compact messages to stay within the context budget.

        Strategy:
        1. Truncate old tool results
        2. If still over threshold, remove old tool-result pairs
        3. If still over, keep only the most recent N messages + system prompt
        """
        keep = keep_last or self.KEEP_RECENT_MESSAGES
        if len(messages) <= keep:
            return messages

        # Step 1: Truncate old tool results
        for m in messages[:-keep]:
            if m.get("role") == "tool":
                content = str(m.get("content", ""))
                if len(content) > self.TRUNCATE_TOOL_CHARS:
                    m["content"] = content[:self.TRUNCATE_TOOL_CHARS] + "..."

        # Step 2: Remove consecutive tool-result pairs from the middle
        compacted = list(messages)
        system_msg = compacted[0] if compacted and compacted[0].get("role") == "system" else None

        # Keep system prompt + recent messages
        if system_msg:
            compacted = [system_msg] + compacted[-(keep - 1):]
        else:
            compacted = compacted[-keep:]

        # Add a note about compaction
        if len(compacted) < len(messages):
            note = {
                "role": "system",
                "content": f"[Context compacted: {len(messages)} messages → {len(compacted)}. "
                f"Earlier content has been summarized or truncated. "
                f"Continue with the remaining context.]"
            }
            compacted.insert(1 if system_msg else 0, note)

        logger.info(f"Compacted: {len(messages)} → {len(compacted)} messages")
        return compacted

    def compact_emergency(self, messages: list[dict]) -> list[dict]:
        """Emergency compaction: keep only system + last 8 messages."""
        return self.compact(messages, keep_last=8)

    # ── Summarization ──────────────────────────────────────────

    async def summarize(
        self, messages: list[dict], llm_provider=None
    ) -> SummaryResult:
        """Generate an AI summary of earlier conversation turns.

        This is the Copilot equivalent of background summarization.
        Uses a small/utility model to summarize, then replaces early
        messages with the summary.
        """
        if len(messages) <= 8:
            return SummaryResult(
                summary_text="", original_message_count=len(messages),
                state=SummarizerState.IDLE,
            )

        # Extract system + user/assistant messages to summarize
        system_msg = messages[0] if messages[0].get("role") == "system" else None
        to_summarize = messages[1:-6]  # Keep last 6 turns fresh
        recent = messages[-6:]

        if not to_summarize:
            return SummaryResult()

        # Build summarization prompt
        conv_text = "\n".join(
            f"[{m.get('role', '?')}] {str(m.get('content', ''))[:300]}"
            for m in to_summarize
        )

        summary_prompt = (
            "Please create a concise summary of the following conversation. "
            "Focus on: key decisions made, files examined, changes applied, "
            "errors encountered and how they were resolved, and what remains to be done.\n\n"
            f"{conv_text[:3000]}\n\n"
            "Provide the summary in 2-3 paragraphs."
        )

        tokens_before = sum(len(str(m.get("content", ""))) for m in messages) // self.CHARS_PER_TOKEN

        # Try AI summarization if provider is available
        summary_text = ""
        if llvm_provider := llm_provider or self._llm_provider:
            try:
                summary_text = await self._ai_summarize(summary_prompt, llvm_provider)
            except Exception as e:
                logger.warning(f"AI summarization failed: {e}")
                summary_text = self._basic_summarize(to_summarize)

        if not summary_text:
            summary_text = self._basic_summarize(to_summarize)

        # Build compacted messages: system + summary + recent
        new_messages = []
        if system_msg:
            new_messages.append(system_msg)
        new_messages.append({
            "role": "system",
            "content": f"<summary_of_previous_turns>\n{summary_text}\n</summary_of_previous_turns>"
        })
        new_messages.extend(recent)

        tokens_after = sum(len(str(m.get("content", ""))) for m in new_messages) // self.CHARS_PER_TOKEN

        result = SummaryResult(
            summary_text=summary_text,
            original_message_count=len(messages),
            summarized_message_count=len(to_summarize),
            tokens_before=tokens_before,
            tokens_after=tokens_after,
            compression_ratio=tokens_after / max(tokens_before, 1),
            state=SummarizerState.COMPLETED,
        )
        self._last_summary = result
        return result

    async def _ai_summarize(self, prompt: str, provider) -> str:
        """Use the LLM to generate a summary."""
        try:
            msg = await provider.create_completion(
                messages=[
                    {"role": "system", "content": "You are a conversation summarizer. Be concise."},
                    {"role": "user", "content": prompt},
                ],
                max_tokens=500,
                temperature=0.0,
            )
            return msg.choices[0].message.content or ""
        except Exception:
            return ""

    def _basic_summarize(self, messages: list[dict]) -> str:
        """Basic non-AI summarization: extract key information."""
        roles_seen = set()
        files_mentioned = []
        tools_used = set()
        key_lines = []

        for m in messages:
            role = m.get("role", "")
            roles_seen.add(role)
            content = str(m.get("content", ""))

            # Extract file references
            import re as _re
            for match in _re.finditer(r'(?:file|path)[:\s]+([^\s,;]+)', content, _re.IGNORECASE):
                fname = match.group(1).strip('"\'')
                if fname and fname not in files_mentioned:
                    files_mentioned.append(fname)

            # Detect tool usage
            if role == "tool":
                tools_used.add("tool_executed")
            if role == "assistant" and len(content) > 50:
                key_lines.append(content[:200])

        parts = []
        parts.append(f"Conversation had {len(messages)} messages.")
        if files_mentioned:
            parts.append(f"Files: {', '.join(files_mentioned[:10])}")
        roles_str = ", ".join(sorted(roles_seen))
        parts.append(f"Roles: {roles_str}")
        if tools_used:
            parts.append("Tools were used during this conversation.")

        return " ".join(parts)

    # ── State ──────────────────────────────────────────────────

    def set_llm_provider(self, provider) -> None:
        """Set the LLM provider for AI summarization."""
        self._llm_provider = provider

    def reset(self) -> None:
        self._last_summary = None
        self._bg_state = SummarizerState.IDLE
