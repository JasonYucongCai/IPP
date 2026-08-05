# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/memory_dream.py — Memory Dream: Periodic Knowledge Consolidation (Grok-style)

Ported from Rust: xai-grok-shell session/acp_session_impl/memory_dream.rs

The "dream" is a background knowledge consolidation process:
  1. After a session, the agent reviews conversation history
  2. Extracts key facts, decisions, and patterns
  3. Writes them to MEMORY.md for future sessions
  4. Triggers before compaction or during idle periods

This mirrors how humans consolidate memories during sleep — hence "dream."
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("codex.grok.dream")


# ══════════════════════════════════════════════════════════════════════════════
# Dream Configuration
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class DreamConfig:
    """Configuration for memory consolidation."""
    enabled: bool = True
    min_messages_to_dream: int = 10          # Need at least this many messages
    dream_after_idle_secs: int = 300          # Dream after 5 min of idle
    dream_before_compaction: bool = True      # Dream right before context compaction
    dream_on_session_end: bool = True         # Dream when session ends
    max_dream_entries: int = 20               # Max facts to extract per dream
    dream_output_path: str = ""               # Where to write MEMORY.md
    consolidation_prompt: str = (
        "You are a knowledge consolidator. Review the conversation below and "
        "extract the most important facts, decisions, patterns, and learnings. "
        "Output each as a single bullet point. Focus on:\n"
        "1. Key decisions made and why\n"
        "2. Important file paths and their purposes\n"
        "3. Patterns or conventions established\n"
        "4. Errors encountered and their solutions\n"
        "5. User preferences and requirements\n\n"
        "Conversation:\n{conversation_text}\n\n"
        "Extracted knowledge (one bullet per line):"
    )


# ══════════════════════════════════════════════════════════════════════════════
# Memory Dream
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class DreamResult:
    """Result of a dream consolidation."""
    facts_extracted: int = 0
    written_to: str = ""
    duration_ms: float = 0.0
    error: Optional[str] = None


class MemoryDream:
    """Periodic knowledge consolidation subsystem.

    Usage:
        dream = MemoryDream(llm_provider, config=DreamConfig())
        dream.set_output_path(".grok/memory/MEMORY.md")

        if dream.should_dream(messages, idle_seconds=600):
            result = dream.dream(messages)
            print(f"Consolidated {result.facts_extracted} facts")
    """

    def __init__(self, llm_provider: Any = None, config: Optional[DreamConfig] = None):
        self.config = config or DreamConfig()
        self._llm_provider = llm_provider
        self._last_dream_time: float = 0.0
        self._dream_count: int = 0
        self._total_facts: int = 0

    # ── Detection ─────────────────────────────────────────────────────

    def should_dream(self, messages: list[dict], idle_seconds: float = 0.0) -> bool:
        """Check if conditions are right for a memory dream."""
        if not self.config.enabled:
            return False
        if len(messages) < self.config.min_messages_to_dream:
            return False
        if idle_seconds > 0 and idle_seconds >= self.config.dream_after_idle_secs:
            return True
        return False

    def should_dream_before_compaction(self, messages: list[dict]) -> bool:
        """Check if we should dream before compaction."""
        return (self.config.enabled and self.config.dream_before_compaction
                and len(messages) >= self.config.min_messages_to_dream)

    # ── Dream execution ───────────────────────────────────────────────

    def dream(self, messages: list[dict]) -> DreamResult:
        """Execute a memory dream — extract and consolidate knowledge.

        Returns DreamResult with the number of facts extracted.
        """
        start_time = time.time()

        if not self._llm_provider:
            return DreamResult(error="No LLM provider configured for dreaming")

        if not messages:
            return DreamResult()

        # Format conversation for the consolidation prompt
        conversation_text = self._format_for_dream(messages)

        try:
            response = self._llm_provider.create_completion(
                messages=[
                    {"role": "system", "content": "You are a knowledge consolidator. Be concise and factual."},
                    {"role": "user", "content": self.config.consolidation_prompt.format(
                        conversation_text=conversation_text)},
                ],
                temperature=0.2,
                max_tokens=1000,
            )
            dream_text = response.choices[0].message.content
        except Exception as e:
            return DreamResult(error=f"Dream LLM call failed: {e}")

        # Extract facts (bullet points)
        facts = self._extract_facts(dream_text)

        # Write to MEMORY.md
        output_path = self.config.dream_output_path
        if not output_path:
            output_path = os.path.join(os.getcwd(), ".grok", "memory", "MEMORY.md")

        written = self._write_facts(facts, output_path)

        duration = (time.time() - start_time) * 1000
        self._dream_count += 1
        self._total_facts += len(facts)
        self._last_dream_time = time.time()

        logger.info(f"Dream #{self._dream_count}: {len(facts)} facts consolidated in {duration:.0f}ms")

        return DreamResult(
            facts_extracted=len(facts),
            written_to=written,
            duration_ms=duration,
        )

    def simple_dream(self, messages: list[dict]) -> DreamResult:
        """Simple extractive dream without LLM — scans for key patterns."""
        start_time = time.time()
        facts = []

        # Extract key patterns from conversation
        patterns = [
            ("User requested", r"(?:user|you|can you|please)\s+(.+?)(?:\.|\n|$)"),
            ("File created", r"(?:create|write|make)\s+(?:a\s+)?(?:file\s+)?`?([^\s`]+\.\w+)`?"),
            ("Error encountered", r"(?:error|failed|exception)[:\s]+(.+?)(?:\.|\n|$)"),
            ("Decision made", r"(?:decided|decision|chose|choice)[:\s]+(.+?)(?:\.|\n|$)"),
            ("Tool used", r"(?:used|called|invoked)\s+(?:the\s+)?`?(\w+)`?\s+(?:tool|function)"),
        ]

        for category, pattern in patterns:
            import re
            for msg in messages:
                content = str(msg.get("content", ""))
                matches = re.findall(pattern, content, re.IGNORECASE)
                for m in matches[:3]:
                    facts.append(f"- [{category}] {m.strip()}")

        output_path = self.config.dream_output_path or os.path.join(
            os.getcwd(), ".grok", "memory", "MEMORY.md")
        written = self._write_facts(facts[:self.config.max_dream_entries], output_path)

        duration = (time.time() - start_time) * 1000
        self._dream_count += 1
        self._total_facts += len(facts)
        self._last_dream_time = time.time()

        return DreamResult(facts_extracted=len(facts), written_to=written, duration_ms=duration)

    # ── Internal ──────────────────────────────────────────────────────

    def _format_for_dream(self, messages: list[dict]) -> str:
        """Format messages into a concise text for the consolidation prompt."""
        parts = []
        for msg in messages[-30:]:  # Last 30 messages
            role = msg.get("role", "unknown")
            content = str(msg.get("content", ""))
            if not content:
                continue
            if len(content) > 300:
                content = content[:300] + "..."
            parts.append(f"[{role.upper()}]: {content}")
        return "\n\n".join(parts)

    def _extract_facts(self, dream_text: str) -> list[str]:
        """Extract bullet-point facts from dream text."""
        facts = []
        for line in dream_text.split("\n"):
            stripped = line.strip()
            if stripped.startswith(("- ", "* ", "• ", "1. ", "2. ", "3. ")):
                fact = stripped.lstrip("- *•1234567890. ").strip()
                if len(fact) > 10:  # Ignore trivial bullets
                    facts.append(fact)
        return facts[:self.config.max_dream_entries]

    def _write_facts(self, facts: list[str], output_path: str) -> str:
        """Append facts to MEMORY.md."""
        if not facts:
            return ""

        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        timestamp = time.strftime("%Y-%m-%d %H:%M")
        header = f"\n\n## Dream #{self._dream_count + 1} — {timestamp}\n"
        content = header + "\n".join(f"- {f}" for f in facts) + "\n"

        mode = "a" if os.path.exists(output_path) else "w"
        with open(output_path, mode, encoding="utf-8") as f:
            f.write(content)

        return output_path

    def reset(self) -> None:
        """Reset dream state."""
        self._last_dream_time = 0.0
        self._dream_count = 0
        self._total_facts = 0

    def get_stats(self) -> dict:
        """Get dream statistics."""
        return {
            "enabled": self.config.enabled,
            "dream_count": self._dream_count,
            "total_facts": self._total_facts,
            "last_dream_time": self._last_dream_time,
        }
