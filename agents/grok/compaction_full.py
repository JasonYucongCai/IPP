# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/compaction_full.py — Full-replace compaction (Rust port)

Port of grok-build-main/crates/common/xai-grok-compaction/
code_compaction/ + xai-compaction-transcript/:

  • FULL-REPLACE strategy: sample a summary (dedicated model, with
    retries) → guard against degenerate summaries → assemble a fresh
    history [System(compact prompt), User(summary + file refs)] +
    the current-turn tail.
  • select_turns_to_compact — tool-pair-safe tail selection (never
    splits assistant tool_calls from its ToolResults).
  • Two-pass prefire (shell prefire): pass 1 summarizes ~95% of the
    history (token-weighted split snapped to tool-call boundaries) →
    NOTE₁; pass 2 rewrites NOTE₁ + the 5% tail → NOTE₂.
  • Segment archive: compaction/segment_NNN.md + INDEX.md with
    CompactionDetail (none|minimal|balanced|verbose).
  • append_reminder_block — <system-reminder> formatting.
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional

from agents.grok.token_estimation import estimate_tokens

logger = logging.getLogger("codex.compaction_full")

TWO_PASS_DEFAULT_SPLIT_FRACTION = 0.95
NOTE1_MAX_CHARS = 12_000
SEGMENT_VERBATIM_CAP = 512 * 1024


SELF_SUMMARIZATION_PROMPT = """You are helping to compact the conversation history of a coding agent session.

Summarize the conversation below. Preserve ALL of the following:
- User instructions and preferences
- Decisions made and their rationale
- Files created, modified, or deleted (with exact paths)
- Errors encountered and how they were resolved
- Incomplete tasks and follow-up items
- Key code patterns, commands, and their outputs (when critical)

Be information-dense. The summary REPLACES the summarized messages.

## Conversation:
{conversation}

## Summary:"""


class CompactionDetail(Enum):
    """Port of CompactionDetail — per-turn verbosity in the archive."""
    None_ = "none"
    Minimal = "minimal"
    Balanced = "balanced"
    Verbose = "verbose"


@dataclass
class CompactionConfig:
    detail: CompactionDetail = CompactionDetail.Balanced
    balanced_text_cap: int = 2000
    balanced_response_cap: int = 500
    verbatim_cap: int = SEGMENT_VERBATIM_CAP
    note1_max_chars: int = NOTE1_MAX_CHARS
    split_fraction: float = TWO_PASS_DEFAULT_SPLIT_FRACTION
    degenerate_min_chars: int = 20
    degenerate_max_ratio: float = 0.01


# ══════════════════════════════════════════════════════════════════════════════
# Tool-pair-safe turn selection — port of select_turns_to_compact
# ══════════════════════════════════════════════════════════════════════════════

def select_turns_to_compact(messages: list, keep_tail_tokens: int,
                            tokenizer: Optional[Callable[[str], int]] = None,
                            ) -> int:
    """Return the index that splits history safely.

    The split never lands between an assistant tool_calls message and
    its ToolResults — the whole tool group moves to the tail side.
    """
    estimate = tokenizer or estimate_tokens
    total = sum(estimate(str(m.get("content", ""))) for m in messages)
    if total <= keep_tail_tokens:
        return len(messages)

    target_tail = keep_tail_tokens
    acc = 0
    split = len(messages)
    for i in range(len(messages) - 1, -1, -1):
        acc += estimate(str(messages[i].get("content", "")))
        if acc >= target_tail:
            split = i
            break

    # Snap forward so an assistant tool_calls message is never split
    # from the tool results that follow it.
    while split < len(messages) and split > 0:
        if messages[split - 1].get("role") == "assistant" and \
                messages[split - 1].get("tool_calls"):
            split -= 1
        else:
            break
    return split


# ══════════════════════════════════════════════════════════════════════════════
# Degenerate-summary guards — port of is_degenerate_summary
# ══════════════════════════════════════════════════════════════════════════════

def is_degenerate_summary(summary: str, original_chars: int,
                          config: CompactionConfig) -> bool:
    """True when a summary is too short or too lossy to keep."""
    if not summary or not summary.strip():
        return True
    if len(summary) < config.degenerate_min_chars:
        return True
    if original_chars > 0:
        ratio = len(summary) / original_chars
        if ratio < config.degenerate_max_ratio:
            return True
    return False


def format_compact_summary(summary: str, *, file_refs: list = None) -> str:
    """The User message content of a compacted history (summary + file
    references)."""
    parts = ["# Conversation summary", "", summary]
    if file_refs:
        parts.append("")
        parts.append("## Files referenced in this conversation")
        parts.extend(f"- {f}" for f in file_refs)
    return "\n".join(parts)


# ══════════════════════════════════════════════════════════════════════════════
# Full-replace compaction — port of apply_full_replace_compaction
# ══════════════════════════════════════════════════════════════════════════════

def apply_full_replace_compaction(
        messages: list,
        provider: Any,
        *,
        system_prompt: str = "",
        keep_tail_messages: int = 8,
        config: Optional[CompactionConfig] = None,
        file_refs: Optional[list] = None,
        summarizer: Optional[Callable[[str], str]] = None,
) -> tuple[list, str]:
    """Full-replace compaction: fresh compacted history + current tail.

    Returns (new_messages, summary). Uses the dedicated summarizer
    (default: the provider's non-streaming completion).
    """
    cfg = config or CompactionConfig()
    if not messages or len(messages) <= keep_tail_messages + 4:
        return list(messages), ""

    tail = messages[-keep_tail_messages:]
    old = messages[:-keep_tail_messages]
    conversation = "\n".join(
        f"[{m.get('role', '?')}] {str(m.get('content', ''))[:600]}"
        for m in old)

    summary = _sample_summary(conversation, provider, summarizer, cfg)
    if summary is None:
        return list(messages), ""

    user_content = format_compact_summary(summary, file_refs=file_refs)
    compact_system = (system_prompt or
                      "You are a coding agent. Earlier conversation "
                      "content has been compacted.")
    rebuilt = [
        {"role": "system", "content": compact_system},
        {"role": "user", "content": user_content},
        {"role": "assistant", "content":
         "Understood. I will continue from the compacted context."},
    ] + tail
    return rebuilt, summary


def _sample_summary(conversation: str, provider: Any,
                    summarizer: Optional[Callable[[str], str]],
                    cfg: CompactionConfig) -> Optional[str]:
    """sample_summary_with_retries — degenerate summaries are retried
    once with truncated input, then rejected."""
    prompt = SELF_SUMMARIZATION_PROMPT.format(conversation=conversation)
    for attempt in range(2):
        summary = None
        if summarizer is not None:
            try:
                summary = summarizer(prompt)
            except Exception as e:
                logger.warning("summarizer failed: %s", e)
        elif provider is not None:
            try:
                reply = provider.create_completion(
                    messages=[{"role": "system",
                               "content": "You compact conversation history."},
                              {"role": "user", "content": prompt}],
                    tools=None, temperature=0.2, max_tokens=1024)
                choice = (reply.get("choices") or [{}])[0] \
                    if isinstance(reply, dict) else None
                if choice is not None:
                    summary = str(choice.get("message", {})
                                  .get("content", "")).strip() or None
            except Exception as e:
                logger.warning("compaction sampling failed: %s", e)
                return None
        if summary and not is_degenerate_summary(summary, len(conversation),
                                                 cfg):
            return summary
        conversation = conversation[:len(conversation) * 3 // 4]
    return None


# ══════════════════════════════════════════════════════════════════════════════
# Two-pass prefire — port of two_pass.rs
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class TwoPassResult:
    note1: str = ""
    note2: str = ""
    split_index: int = 0

    @property
    def note(self) -> str:
        return self.note2 or self.note1


def two_pass_prefire(messages: list, provider: Any,
                     summarizer: Optional[Callable[[str], str]] = None,
                     config: Optional[CompactionConfig] = None,
                     ) -> TwoPassResult:
    """Shell prefire: NOTE₁ = summary of ~95% of history; NOTE₂ =
    rewrite of NOTE₁ + the 5% tail at compaction time."""
    cfg = config or CompactionConfig()
    total_tokens = estimate_tokens(
        " ".join(str(m.get("content", "")) for m in messages))
    keep_tokens = int(total_tokens * (1.0 - cfg.split_fraction)) + 200
    split = select_turns_to_compact(messages, keep_tokens)

    head = messages[:split]
    head_text = "\n".join(
        f"[{m.get('role', '?')}] {str(m.get('content', ''))[:600]}"
        for m in head)
    note1 = _sample_summary(head_text, provider, summarizer, cfg) or ""
    if len(note1) > cfg.note1_max_chars:
        note1 = note1[:cfg.note1_max_chars] + "\n...[NOTE₁ truncated]"

    tail = messages[split:]
    tail_text = "\n".join(
        f"[{m.get('role', '?')}] {str(m.get('content', ''))[:400]}"
        for m in tail)
    note2 = _sample_summary(
        f"# Earlier summary\n{note1}\n\n# Recent tail\n{tail_text}",
        provider, summarizer, cfg) or note1
    return TwoPassResult(note1=note1, note2=note2, split_index=split)


# ══════════════════════════════════════════════════════════════════════════════
# Segment archive — port of xai-compaction-transcript
# ══════════════════════════════════════════════════════════════════════════════

ROLE_MAP = {"system": "System", "user": "Human", "assistant": "Assistant",
            "tool": "Function"}


def render_segment_to_markdown(messages: list,
                               detail: CompactionDetail =
                               CompactionDetail.Balanced,
                               config: Optional[CompactionConfig] = None,
                               ) -> str:
    """Self-contained Markdown rendering of compacted segments."""
    cfg = config or CompactionConfig()
    lines = ["# Compacted conversation segment", ""]
    for msg in messages:
        role = ROLE_MAP.get(msg.get("role", "user"), "Human")
        content = str(msg.get("content", ""))
        if msg.get("role") == "tool":
            lines.append(f"## Function result ({msg.get('tool_call_id', '')})")
        else:
            lines.append(f"## {role}")
        if detail == CompactionDetail.None_:
            continue
        if detail == CompactionDetail.Minimal and msg.get("role") == "tool":
            content = content[:100]
        elif detail == CompactionDetail.Balanced:
            cap = (cfg.balanced_response_cap
                   if msg.get("role") in ("tool", "assistant")
                   else cfg.balanced_text_cap)
            if len(content) > cap:
                content = content[:cap] + " …[truncated]"
        if len(content) > cfg.verbatim_cap:
            content = content[:cfg.verbatim_cap] + "\n…[verbatim cap]"
        lines.append("")
        lines.append(content)
        lines.append("")
    return "\n".join(lines)


class SegmentArchive:
    """compaction/segment_NNN.md + INDEX.md writer."""

    def __init__(self, archive_dir: str = ""):
        base = Path(archive_dir) if archive_dir else \
            Path(".grok") / "compaction"
        base.mkdir(parents=True, exist_ok=True)
        self.dir = base
        self._lock = threading.Lock()
        self._segments = self._load_index()

    def _load_index(self) -> dict:
        index_path = self.dir / "INDEX.md"
        segments: dict = {}
        if not index_path.is_file():
            return segments
        try:
            for line in index_path.read_text(
                    encoding="utf-8").splitlines():
                m = re.match(r"\| (\d+) \| (segment_\d+\.md) \| (\d+) \| "
                             r"(\d+) \| (.+) \|", line)
                if m:
                    segments[int(m.group(1))] = {
                        "file": m.group(2), "turns": int(m.group(3)),
                        "bytes": int(m.group(4)),
                        "keywords": m.group(5).strip()}
        except OSError:
            pass
        return segments

    def write_segment(self, messages: list, *,
                      keywords: str = "",
                      detail: CompactionDetail = CompactionDetail.Balanced,
                      config: Optional[CompactionConfig] = None) -> str:
        """Archive one compacted segment; returns its filename."""
        with self._lock:
            number = len(self._segments) + 1
            filename = f"segment_{number:03d}.md"
            content = render_segment_to_markdown(messages, detail, config)
            (self.dir / filename).write_text(content, encoding="utf-8")
            byte_count = len(content.encode("utf-8"))
            self._segments[number] = {"file": filename,
                                      "turns": len(messages),
                                      "bytes": byte_count,
                                      "keywords": keywords or ""}
            self._write_index()
            return filename

    def _write_index(self) -> None:
        lines = ["| Segment | File | Turns | Approx bytes | Keywords |",
                 "|---------|------|-------|--------------|----------|"]
        for number in sorted(self._segments):
            seg = self._segments[number]
            lines.append(f"| {number} | {seg['file']} | {seg['turns']} | "
                         f"{seg['bytes']} | {seg['keywords']} |")
        (self.dir / "INDEX.md").write_text("\n".join(lines) + "\n",
                                           encoding="utf-8")

    def stats(self) -> dict:
        return {"segments": len(self._segments),
                "dir": str(self.dir)}


# ══════════════════════════════════════════════════════════════════════════════
# Reminder block — port of reminder/append_reminder_block
# ══════════════════════════════════════════════════════════════════════════════

def append_reminder_block(messages: list, reminder: str) -> list:
    """Append a <system-reminder> block (active-agent-state format)."""
    block = f"<system-reminder>\n{reminder}\n</system-reminder>"
    out = list(messages)
    if out and out[-1].get("role") == "system" and \
            out[-1].get("content", "").startswith("<system-reminder>"):
        out[-1] = {"role": "system",
                   "content": out[-1]["content"] + "\n\n" + block}
    else:
        out.append({"role": "system", "content": block})
    return out
