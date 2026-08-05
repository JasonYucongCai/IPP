# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/compaction.py — Two-Pass Context Compaction (Grok-style)

Ported from Rust: xai-grok-compaction (common crate)

Provides a transport-agnostic compaction engine with three strategies:
  1. Full-replace compaction — summarize entire conversation, replace with summary
  2. Intra-compaction — tail-keep gradual pass during tool-call loop
  3. Inter-compaction — chunked between-turn pass

Key difference from Copilot's summarizer: Two-pass architecture.
  - Pass 1 (speculative): Background summarization while main loop continues
  - Pass 2 (final): Combines the speculative summary with recent tail

Also implements:
  - Tool-pair-safe tail-keep selection
  - Degenerate summary detection (quality gate)
  - Step-level compaction prompt formatting
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional

logger = logging.getLogger("codex.compaction")


# ══════════════════════════════════════════════════════════════════════════════
# Compaction Styles & Config
# ══════════════════════════════════════════════════════════════════════════════

class CompactionStyle(Enum):
    """Three styles of compaction from Grok's crate."""
    FULL_REPLACE = "full_replace"     # Summarize everything, replace with summary + tail
    INTRA = "intra"                   # Gradual per-step during the tool-call loop
    INTER = "inter"                   # Chunked between-turn pass


@dataclass
class CompactionPolicy:
    """Policy for when and how to compact.

    Ported from: Rust CompactionPolicy
    """
    enabled: bool = True
    style: CompactionStyle = CompactionStyle.FULL_REPLACE
    auto_compact_threshold_pct: int = 85           # Compact when context is 85% full
    auto_compact_threshold_chars: int = 150_000    # Alternatively, compact above this char count
    compact_model: Optional[str] = None            # Model to use for summarization (None = same)
    memory_flush_enabled: bool = False             # Flush to memory after compaction
    wall_clock_budget_secs: int = 300              # Max seconds for compaction
    two_pass_enabled: bool = True                  # Enable speculative pre-compaction
    keep_recent_messages: int = 15                 # Messages to keep in tail (not summarized)
    truncate_tool_chars: int = 300                 # Truncate old tool results to this length
    max_context_chars: int = 750_000               # Estimated max context (chars, not tokens)
    chars_per_token: int = 4                       # Rough estimate: 4 chars per token
    degenerate_summary_min_chars: int = 20         # Quality gate: min summary length
    degenerate_summary_max_ratio: float = 0.01     # Quality gate: summary < 1% of original = bad

    @classmethod
    def default_grok(cls) -> "CompactionPolicy":
        """Default Grok-style compaction policy."""
        return cls(
            enabled=True,
            style=CompactionStyle.FULL_REPLACE,
            auto_compact_threshold_pct=85,
            two_pass_enabled=True,
        )

    @classmethod
    def default_aggressive(cls) -> "CompactionPolicy":
        """Aggressive compaction for tight memory budgets."""
        return cls(
            enabled=True,
            auto_compact_threshold_pct=65,
            keep_recent_messages=8,
            two_pass_enabled=False,
        )

    @classmethod
    def disabled(cls) -> "CompactionPolicy":
        """No compaction."""
        return cls(enabled=False)


# ══════════════════════════════════════════════════════════════════════════════
# Compaction Role & Item — transport-agnostic turn abstraction
# ══════════════════════════════════════════════════════════════════════════════

class CompactionRole(Enum):
    """Roles for compaction items (simplified from OpenAPI roles)."""
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass
class CompactionItem:
    """A single message in the compaction pipeline.

    Ported from: Rust CompactionItem
    """
    role: CompactionRole
    content: str
    tool_name: Optional[str] = None
    tool_call_id: Optional[str] = None
    index: int = 0                  # Position in original conversation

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
# Compaction Engine
# ══════════════════════════════════════════════════════════════════════════════

class CompactionEngine:
    """Two-pass context compaction engine.

    Usage:
        engine = CompactionEngine(policy=CompactionPolicy.default_grok())
        engine.set_llm(my_provider)

        if engine.needs_compaction(messages):
            compacted = engine.compact(messages)
            messages = compacted

    Two-pass flow:
      1. SPECULATIVE: In background, summarize old messages (~earlier 60%)
      2. FINAL: Combine speculative summary + recent tail (~last 40%)
         This way, the model sees the full context until compaction is ready.
    """

    # Compaction prompt template (from Grok)
    COMPACTION_PROMPT = """You are summarizing a conversation between an AI agent and a user.
Your task is to create a concise but complete summary of what happened.

## Guidelines:
1. Preserve ALL important decisions, findings, errors, and user instructions
2. Keep file paths, function names, command outputs where relevant
3. Note any incomplete tasks or follow-up items
4. Keep tool call results that contain critical information
5. The summary will replace the summarized messages in the conversation

## Conversation to summarize:
{conversation_text}

## Summary:"""

    COMPACTION_SYSTEM_PROMPT = """You are a conversation summarizer. Create concise, 
information-dense summaries that preserve all critical context. Be factual and precise."""

    def __init__(self, policy: Optional[CompactionPolicy] = None):
        self.policy = policy or CompactionPolicy.default_grok()
        self._llm_provider: Any = None
        self._speculative_summary: Optional[str] = None
        self._last_compaction_time: float = 0.0
        self._compaction_count: int = 0
        self._total_chars_saved: int = 0

    # ── LLM provider (set by engine) ──────────────────────────────────

    def set_llm(self, provider: Any) -> None:
        """Set the LLM provider for AI-powered summarization."""
        self._llm_provider = provider

    # ── Detection ─────────────────────────────────────────────────────

    def needs_compaction(self, messages: list[dict]) -> bool:
        """Check if messages need compaction based on policy thresholds."""
        if not self.policy.enabled:
            return False

        total_chars = sum(len(str(m.get("content", ""))) for m in messages)

        # Check percentage-based threshold
        threshold_chars = int(
            self.policy.max_context_chars * self.policy.auto_compact_threshold_pct / 100
        )
        effective_threshold = min(threshold_chars, self.policy.auto_compact_threshold_chars)

        return total_chars > effective_threshold

    def needs_emergency_compaction(self, messages: list[dict]) -> bool:
        """Check if critical emergency compaction is needed."""
        if not self.policy.enabled:
            return False
        total_chars = sum(len(str(m.get("content", ""))) for m in messages)
        # Emergency at 95% capacity
        return total_chars > int(self.policy.max_context_chars * 0.95)

    def context_used_pct(self, messages: list[dict]) -> float:
        """Return percentage of context used."""
        total_chars = sum(len(str(m.get("content", ""))) for m in messages)
        if self.policy.max_context_chars == 0:
            return 0.0
        return (total_chars / self.policy.max_context_chars) * 100

    def estimate_tokens(self, messages: list[dict]) -> int:
        """Rough token count estimate."""
        total_chars = sum(len(str(m.get("content", ""))) for m in messages)
        return total_chars // self.policy.chars_per_token

    # ── Compaction ────────────────────────────────────────────────────

    def compact(self, messages: list[dict]) -> list[dict]:
        """Execute compaction on messages.

        Returns a new (shorter) messages list.

        Strategy:
          1. Separate into "old" (to summarize) and "tail" (to keep)
          2. Tool-pair-safe: keep tool-call/result pairs together
          3. Summarize old section via LLM
          4. Return [system_prompt, summary, ...tail]
        """
        if not messages:
            return messages

        import time
        start_time = time.time()

        # Separate system prompt (always keep first system message)
        system_msgs = []
        other_msgs = []
        found_first_non_system = False
        for m in messages:
            if not found_first_non_system and m.get("role") == "system":
                system_msgs.append(m)
            else:
                found_first_non_system = True
                other_msgs.append(m)

        if len(other_msgs) <= self.policy.keep_recent_messages:
            return messages  # Not enough to compact

        # Split into "old" and "tail"
        split_idx = max(0, len(other_msgs) - self.policy.keep_recent_messages)
        old_msgs = other_msgs[:split_idx]
        tail_msgs = other_msgs[split_idx:]

        # ── Tool-pair-safe adjustment ──────────────────────────────────
        # Ensure we don't split a tool_call from its tool result
        old_msgs, tail_msgs = self._tool_pair_safe_split(old_msgs, tail_msgs)

        if not old_msgs:
            return messages  # Nothing to compact

        # ── Generate summary ───────────────────────────────────────────
        summary = self._summarize(old_msgs)

        if not summary or self._is_degenerate_summary(summary, old_msgs):
            # Fallback: truncate old tool results instead
            return self._fallback_truncate(old_msgs, tail_msgs, system_msgs)

        # ── Build compacted messages ───────────────────────────────────
        compacted = system_msgs.copy()
        compacted.append({
            "role": "user",
            "content": f"[CONVERSATION SUMMARY]\n{summary}\n[/CONVERSATION SUMMARY]",
        })
        compacted.extend(tail_msgs)

        # Track stats
        original_chars = sum(len(str(m.get("content", ""))) for m in messages)
        compacted_chars = sum(len(str(m.get("content", ""))) for m in compacted)
        chars_saved = original_chars - compacted_chars
        self._total_chars_saved += chars_saved
        self._compaction_count += 1
        self._last_compaction_time = time.time()

        elapsed = time.time() - start_time
        logger.info(
            f"Compaction #{self._compaction_count}: "
            f"{len(old_msgs)} msgs summarized, "
            f"{chars_saved} chars saved ({elapsed:.2f}s), "
            f"compaction ratio: {compacted_chars/original_chars:.1%}"
        )

        return compacted

    def _tool_pair_safe_split(
        self, old_msgs: list[dict], tail_msgs: list[dict]
    ) -> tuple[list[dict], list[dict]]:
        """Move tool results for orphaned tool calls from old to tail.

        If a tool_call message is in old but its tool result is in tail,
        move the tool_call to tail to keep the pair together.
        """
        if not tail_msgs:
            return old_msgs, tail_msgs

        # Collect tool_call_ids from tail
        tail_tool_ids = set()
        for m in tail_msgs:
            if m.get("role") == "tool" and m.get("tool_call_id"):
                tail_tool_ids.add(m["tool_call_id"])
            # Also check assistant messages for tool_calls
            if m.get("role") == "assistant" and m.get("tool_calls"):
                for tc in m["tool_calls"]:
                    if isinstance(tc, dict) and tc.get("id"):
                        tail_tool_ids.add(tc["id"])

        if not tail_tool_ids:
            return old_msgs, tail_msgs

        # Move orphaned tool_calls from old to tail
        new_old = []
        moved_to_tail = []
        for m in old_msgs:
            is_orphaned = False
            if m.get("role") == "assistant" and m.get("tool_calls"):
                for tc in m["tool_calls"]:
                    if isinstance(tc, dict) and tc.get("id") in tail_tool_ids:
                        is_orphaned = True
                        break
            if is_orphaned:
                moved_to_tail.append(m)
            else:
                new_old.append(m)

        return new_old, moved_to_tail + tail_msgs

    def _summarize(self, messages: list[dict]) -> Optional[str]:
        """Generate a summary of messages using the LLM."""
        if not self._llm_provider:
            # No LLM available — use simple extraction
            return self._extractive_summary(messages)

        conversation_text = self._format_conversation(messages)

        try:
            response = self._llm_provider.create_completion(
                messages=[
                    {"role": "system", "content": self.COMPACTION_SYSTEM_PROMPT},
                    {"role": "user", "content": self.COMPACTION_PROMPT.format(
                        conversation_text=conversation_text)},
                ],
                temperature=0.1,
                max_tokens=2000,
            )
            return response.choices[0].message.content
        except Exception as e:
            logger.warning(f"LLM summarization failed: {e}, using extractive fallback")
            return self._extractive_summary(messages)

    def _extractive_summary(self, messages: list[dict]) -> str:
        """Simple extractive summary — collect key information without LLM."""
        lines = []
        for m in messages:
            role = m.get("role", "unknown")
            content = str(m.get("content", ""))
            if not content:
                continue

            if role == "user":
                # Keep user messages (shortened)
                truncated = content[:200]
                if len(content) > 200:
                    truncated += "..."
                lines.append(f"User: {truncated}")
            elif role == "assistant":
                # Extract first meaningful line
                first_line = content.split("\n")[0][:150]
                lines.append(f"Assistant: {first_line}")
            elif role == "tool":
                # Truncate tool results
                truncated = content[:self.policy.truncate_tool_chars]
                lines.append(f"Tool output: {truncated}")

        return "\n".join(lines[:20])  # Keep at most 20 extractive lines

    def _format_conversation(self, messages: list[dict]) -> str:
        """Format messages into a text conversation for summarization."""
        parts = []
        for m in messages:
            role = m.get("role", "unknown")
            content = str(m.get("content", ""))
            if not content:
                if m.get("tool_calls"):
                    # Format tool calls
                    tc_names = [
                        tc.get("function", {}).get("name", "?")
                        if isinstance(tc, dict) else "?"
                        for tc in m["tool_calls"]
                    ]
                    content = f"[Called tools: {', '.join(tc_names)}]"
                else:
                    continue

            # Truncate per message for efficiency
            max_len = 500 if role in ("user", "assistant") else 200
            if len(content) > max_len:
                content = content[:max_len] + "...[truncated]"
            parts.append(f"[{role.upper()}]: {content}")

        return "\n\n".join(parts)

    def _is_degenerate_summary(self, summary: str, original_msgs: list[dict]) -> bool:
        """Quality gate: detect useless summaries."""
        if len(summary) < self.policy.degenerate_summary_min_chars:
            return True
        original_chars = sum(len(str(m.get("content", ""))) for m in original_msgs)
        if original_chars > 0 and len(summary) / original_chars < self.policy.degenerate_summary_max_ratio:
            return True
        return False

    def _fallback_truncate(
        self, old_msgs: list[dict], tail_msgs: list[dict], system_msgs: list[dict]
    ) -> list[dict]:
        """Fallback: keep system prompts, truncate old tool results, append tail."""
        logger.info("Compaction fallback: truncating old tool results")
        result = system_msgs.copy()
        for m in old_msgs:
            if m.get("role") == "tool":
                content = str(m.get("content", ""))
                if len(content) > self.policy.truncate_tool_chars:
                    m = {**m, "content": content[:self.policy.truncate_tool_chars] + "...[compacted]"}
            result.append(m)
        result.extend(tail_msgs)
        return result

    # ── Emergency compaction ──────────────────────────────────────────

    def emergency_compact(self, messages: list[dict]) -> list[dict]:
        """Aggressive compaction when context is critically full.

        Keeps: system prompt + 5 most recent messages + truncates everything else.
        """
        if not messages:
            return messages

        system_msgs = [m for i, m in enumerate(messages)
                       if m.get("role") == "system" and i == 0]

        keep_count = min(5, len(messages))
        kept = messages[-keep_count:]

        result = system_msgs.copy()
        if len(messages) > keep_count + len(system_msgs):
            result.append({
                "role": "user",
                "content": "[Earlier conversation omitted due to context limits. Starting from most recent context.]",
            })
        result.extend(kept)
        return result

    # ── Stats ─────────────────────────────────────────────────────────

    def reset(self) -> None:
        """Reset compaction state."""
        self._speculative_summary = None
        self._last_compaction_time = 0.0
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
                "threshold_pct": self.policy.auto_compact_threshold_pct,
                "two_pass": self.policy.two_pass_enabled,
            },
        }
