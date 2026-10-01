# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/chat_state.py — Conversation state (Rust port)

Port of grok-build-main/crates/codegen/xai-chat-state/:

The canonical conversation bookkeeping, decoupled from the turn loop:

  • prompt_index — incremented per user turn; user items carry it so
    rewind/fork can truncate to a prompt boundary
  • GetSnapshot / RestoreSnapshot — fork/rewind support
  • RepairHistory — dangling tool-call repair (assistant tool_calls
    with no matching ToolResult get synthetic results; refused while
    a turn is in flight)
  • PruneOldToolResults — PruningConfig port: soft-trim head/tail to
    1500 chars each for tool results over 4000 (keep last 3 turns),
    hard-clear tool results older than 10 turns
  • BeginTurnCapture / TakeTurnMessages — per-turn capture for traces
"""

from __future__ import annotations

import copy
import threading
from dataclasses import dataclass, field
from typing import Any, Optional

SOFT_TRIM_HEAD_CHARS = 1500
SOFT_TRIM_TAIL_CHARS = 1500
SOFT_TRIM_THRESHOLD = 4000
KEEP_RECENT_TURNS = 3
HARD_CLEAR_TURNS = 10


@dataclass
class PruningConfig:
    """Port of PruningConfig (chat-state/types.rs)."""
    soft_trim_head: int = SOFT_TRIM_HEAD_CHARS
    soft_trim_tail: int = SOFT_TRIM_TAIL_CHARS
    soft_trim_threshold: int = SOFT_TRIM_THRESHOLD
    keep_recent_turns: int = KEEP_RECENT_TURNS
    hard_clear_turns: int = HARD_CLEAR_TURNS


@dataclass
class ChatStateSnapshot:
    """Full serializable state (ChatStateSnapshot port)."""
    messages: list = field(default_factory=list)
    prompt_index: int = 0
    total_tokens: int = 0
    edited_paths: list = field(default_factory=list)
    last_compaction_prompt_index: int = 0

    def to_dict(self) -> dict:
        return {
            "messages": [dict(m) for m in self.messages],
            "prompt_index": self.prompt_index,
            "total_tokens": self.total_tokens,
            "edited_paths": list(self.edited_paths),
            "last_compaction_prompt_index":
                self.last_compaction_prompt_index,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ChatStateSnapshot":
        return cls(
            messages=[dict(m) for m in data.get("messages", [])],
            prompt_index=int(data.get("prompt_index", 0)),
            total_tokens=int(data.get("total_tokens", 0)),
            edited_paths=list(data.get("edited_paths", [])),
            last_compaction_prompt_index=int(
                data.get("last_compaction_prompt_index", 0)))


class ChatState:
    """The conversation's canonical memory (single writer).

    The engine mutates it only between sampling rounds; the turn loop
    reads snapshots. Fork/rewind operate on whole-state snapshots —
    the same safety model as the Rust actor.
    """

    def __init__(self, messages: Optional[list] = None,
                 prompt_index: int = 0,
                 pruning: Optional[PruningConfig] = None,
                 backing_list: Optional[list] = None):
        # backing_list: wrap the engine's live list (no copy) — the
        # engine owns public `messages`; ChatState owns the bookkeeping.
        if backing_list is not None:
            self._messages = backing_list
        else:
            self._messages = [dict(m) for m in (messages or [])]
        self.prompt_index = prompt_index
        self.total_tokens = 0
        self.edited_paths: set = set()
        self.last_compaction_prompt_index = 0
        self.pruning = pruning or PruningConfig()
        self._lock = threading.Lock()
        self._turn_in_flight = False
        self._turn_capture: Optional[list] = None
        self._snapshot_stack: list = []

    # ── mutations (commands.rs port) ───────────────────────────────────

    def push_user(self, content: str, *, synthetic: bool = False,
                  mark_prompt_boundary: bool = True) -> dict:
        with self._lock:
            msg = {"role": "user", "content": content}
            if mark_prompt_boundary:
                self.prompt_index += 1
                msg["prompt_index"] = self.prompt_index
            if synthetic:
                msg["synthetic"] = True
            self._messages.append(msg)
            return msg

    def push_assistant(self, content: str, tool_calls: Optional[list] = None
                       ) -> dict:
        with self._lock:
            msg: dict = {"role": "assistant", "content": content}
            if tool_calls:
                msg["tool_calls"] = tool_calls
            self._messages.append(msg)
            return msg

    def push_tool_result(self, tool_call_id: str, content: str) -> dict:
        with self._lock:
            msg = {"role": "tool", "tool_call_id": tool_call_id,
                   "content": content}
            self._messages.append(msg)
            return msg

    def replace_system_head(self, content: str) -> None:
        """Atomic system-prompt swap (ReplaceSystemHead)."""
        with self._lock:
            if self._messages and self._messages[0]["role"] == "system":
                self._messages[0] = {"role": "system", "content": content}
            else:
                self._messages.insert(0, {"role": "system",
                                          "content": content})

    def record_tokens(self, total: int) -> None:
        with self._lock:
            self.total_tokens += total

    def note_edited_path(self, path: str) -> None:
        with self._lock:
            self.edited_paths.add(path)

    # ── queries ────────────────────────────────────────────────────────

    def messages(self) -> list:
        with self._lock:
            return [dict(m) for m in self._messages]

    def message_count(self) -> int:
        with self._lock:
            return len(self._messages)

    def get_estimated_total_tokens(self, estimator=None) -> int:
        from agents.grok.token_estimation import estimate_history_tokens
        with self._lock:
            return estimate_history_tokens(self._messages)

    # ── snapshot / restore (fork + rewind) ─────────────────────────────

    def snapshot(self) -> ChatStateSnapshot:
        with self._lock:
            return ChatStateSnapshot(
                messages=[copy.deepcopy(m) for m in self._messages],
                prompt_index=self.prompt_index,
                total_tokens=self.total_tokens,
                edited_paths=sorted(self.edited_paths),
                last_compaction_prompt_index=
                self.last_compaction_prompt_index)

    def restore(self, snapshot: ChatStateSnapshot) -> None:
        with self._lock:
            self._messages = copy.deepcopy(snapshot.messages)
            self.prompt_index = snapshot.prompt_index
            self.total_tokens = snapshot.total_tokens
            self.edited_paths = set(snapshot.edited_paths)
            self.last_compaction_prompt_index = \
                snapshot.last_compaction_prompt_index

    def push_snapshot(self) -> None:
        self._snapshot_stack.append(self.snapshot())

    def pop_snapshot(self) -> Optional[ChatStateSnapshot]:
        if not self._snapshot_stack:
            return None
        return self._snapshot_stack.pop()

    # ── rewind to a prompt boundary ────────────────────────────────────

    def rewind_to_prompt(self, prompt_index: int) -> bool:
        """Truncate the history AT the user item with the given
        prompt_index — that item is KEPT (it is the boundary)."""
        with self._lock:
            for i, msg in enumerate(self._messages):
                if msg.get("prompt_index") == prompt_index:
                    self._messages = self._messages[:i + 1]
                    self.prompt_index = prompt_index
                    return True
            return False

    def rewind_to_last_user(self) -> bool:
        with self._lock:
            for i in range(len(self._messages) - 1, -1, -1):
                if self._messages[i]["role"] == "user":
                    self._messages = self._messages[:i + 1]
                    return True
            return False

    # ── repair ─────────────────────────────────────────────────────────

    def repair_history(self) -> int:
        """Dangling tool-call repair (RepairHistory port).

        Assistant tool_calls with no matching ToolResult get synthetic
        results; orphan ToolResults are dropped. Refused while a turn
        is in flight.
        """
        with self._lock:
            if self._turn_in_flight:
                return 0
            repaired = 0
            pending: dict = {}
            rebuilt: list = []
            for msg in self._messages:
                if msg["role"] == "assistant" and msg.get("tool_calls"):
                    for tc in msg["tool_calls"]:
                        pending[tc.get("id", "")] = tc
                    rebuilt.append(msg)
                elif msg["role"] == "tool":
                    call_id = msg.get("tool_call_id", "")
                    if call_id in pending:
                        del pending[call_id]
                        rebuilt.append(msg)
                    else:
                        repaired += 1        # orphan dropped
                else:
                    rebuilt.append(msg)
            for call_id, tc in pending.items():
                rebuilt.append({"role": "tool", "tool_call_id": call_id,
                                "content": "[Tool call was not executed] "
                                "(repaired)"})
                repaired += 1
            self._messages = rebuilt
            return repaired

    # ── pruning ────────────────────────────────────────────────────────

    def prune_old_tool_results(self) -> int:
        """PruneOldToolResults — the Rust PruningConfig behavior."""
        with self._lock:
            pruned = 0
            # turn index: number of user messages seen so far
            turn_indices = self._turn_indices()
            total_turns = self.prompt_index
            for i, msg in enumerate(self._messages):
                if msg["role"] != "tool":
                    continue
                turn_no = turn_indices.get(i, total_turns)
                age = total_turns - turn_no
                if age > self.pruning.hard_clear_turns:
                    self._messages[i] = {"role": "tool",
                                         "tool_call_id":
                                         msg.get("tool_call_id", ""),
                                         "content": "[old tool result cleared]"}
                    pruned += 1
                    continue
                content = str(msg.get("content", ""))
                if age >= self.pruning.keep_recent_turns and \
                        len(content) > self.pruning.soft_trim_threshold:
                    self._messages[i]["content"] = (
                        content[:self.pruning.soft_trim_head]
                        + "\n...[trimmed middle]...\n"
                        + content[-self.pruning.soft_trim_tail:])
                    pruned += 1
            return pruned

    def _turn_indices(self) -> dict:
        """Map message index → the prompt_index of its enclosing turn."""
        result: dict = {}
        current = 0
        for i, msg in enumerate(self._messages):
            if msg.get("prompt_index"):
                current = msg["prompt_index"]
            result[i] = current
        return result

    # ── per-turn capture ───────────────────────────────────────────────

    def begin_turn_capture(self) -> None:
        with self._lock:
            self._turn_in_flight = True
            self._turn_capture = [dict(m) for m in self._messages]

    def take_turn_messages(self) -> list:
        """The messages added since BeginTurnCapture."""
        with self._lock:
            if self._turn_capture is None:
                return []
            start = len(self._turn_capture)
            return [dict(m) for m in self._messages[start:]]

    def end_turn_capture(self) -> None:
        with self._lock:
            self._turn_in_flight = False
            self._turn_capture = None

    @property
    def turn_in_flight(self) -> bool:
        with self._lock:
            return self._turn_in_flight

    def __len__(self) -> int:
        return self.message_count()
