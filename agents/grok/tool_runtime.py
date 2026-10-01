# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/tool_runtime.py — Tool runtime contract (Rust port)

Port of grok-build-main/crates/common/xai-tool-runtime/ + the output
caps and same-file serialization from xai-grok-tools/:

  • ToolStream<T> = [Progress(message, progress?)*, Terminal(Result)]
  • ToolNotification types (BashExecutionBackgrounded/Complete/Failed/
    Timeout, BashOutputChunk, FileRead/FileWritten, UserQuestionAsked,
    PlanModeEntered/Exited, ScheduledTask*)
  • ToolError{kind}
  • DEFAULT_TOOL_OUTPUT_BYTES = 40_000, DEFAULT_TOOL_OUTPUT_CHARS =
    20_000 (bash)
  • Same-file calls serialized behind per-path mutexes
    (lock_path_for_args: file_path/path/target_file keys); everything
    else runs concurrently (FuturesOrdered semantics)
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Generator, Optional


# ══════════════════════════════════════════════════════════════════════════════
# Tool stream — port of ToolStream<T>
# ══════════════════════════════════════════════════════════════════════════════

class StreamItemKind(Enum):
    Progress = "progress"
    Terminal = "terminal"


@dataclass
class ToolProgressItem:
    message: str
    progress: Optional[float] = None      # 0-1

    def to_dict(self) -> dict:
        return {"kind": "progress", "message": self.message,
                "progress": self.progress}


@dataclass
class ToolTerminalItem:
    result: Any                             # the tool's output payload

    def to_dict(self) -> dict:
        return {"kind": "terminal", "result": self.result}


class ToolErrorKind(Enum):
    InvalidArguments = "invalid_arguments"
    NotImplemented = "not_implemented"
    Execution = "execution"
    Cancelled = "cancelled"
    Timeout = "timeout"


@dataclass
class ToolError(Exception):
    kind: ToolErrorKind
    message: str = ""

    def __str__(self) -> str:
        return f"[{self.kind.value}] {self.message}"


# ══════════════════════════════════════════════════════════════════════════════
# Tool notifications — port of xai-tool-runtime/notification.rs
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ToolNotification:
    """One typed notification streamed to the client (pager)."""
    kind: str                                # notification type name
    payload: dict = field(default_factory=dict)

    @classmethod
    def bash_backgrounded(cls, task_id: str) -> "ToolNotification":
        return cls("BashExecutionBackgrounded", {"task_id": task_id})

    @classmethod
    def bash_complete(cls, task_id: str, exit_code: int) -> "ToolNotification":
        return cls("BashExecutionComplete",
                   {"task_id": task_id, "exit_code": exit_code})

    @classmethod
    def bash_failed(cls, task_id: str, error: str) -> "ToolNotification":
        return cls("BashExecutionFailed",
                   {"task_id": task_id, "error": error})

    @classmethod
    def bash_timeout(cls, task_id: str) -> "ToolNotification":
        return cls("BashExecutionTimeout", {"task_id": task_id})

    @classmethod
    def bash_output_chunk(cls, task_id: str, chunk: str) -> "ToolNotification":
        return cls("BashOutputChunk", {"task_id": task_id, "chunk": chunk})

    @classmethod
    def file_read(cls, path: str) -> "ToolNotification":
        return cls("FileRead", {"path": path})

    @classmethod
    def file_written(cls, path: str) -> "ToolNotification":
        return cls("FileWritten", {"path": path})

    @classmethod
    def plan_mode_entered(cls) -> "ToolNotification":
        return cls("PlanModeEntered", {})

    @classmethod
    def plan_mode_exited(cls) -> "ToolNotification":
        return cls("PlanModeExited", {})

    @classmethod
    def user_question_asked(cls, question_id: str) -> "ToolNotification":
        return cls("UserQuestionAsked", {"question_id": question_id})

    @classmethod
    def scheduled_task(cls, task_id: str, action: str) -> "ToolNotification":
        return cls(f"ScheduledTask{action}", {"task_id": task_id})

    def to_dict(self) -> dict:
        return {"kind": self.kind, "payload": self.payload}


# ══════════════════════════════════════════════════════════════════════════════
# Output caps — port of xai-grok-tools output limits
# ══════════════════════════════════════════════════════════════════════════════

DEFAULT_TOOL_OUTPUT_BYTES = 40_000
DEFAULT_TOOL_OUTPUT_CHARS = 20_000
MCP_MAX_OUTPUT_BYTES = 40_000


def cap_tool_output(text: str, *,
                    max_chars: int = DEFAULT_TOOL_OUTPUT_CHARS,
                    max_bytes: int = DEFAULT_TOOL_OUTPUT_BYTES) -> str:
    """Enforce the grok tool-output caps (chars for bash, bytes global)."""
    if text is None:
        return ""
    text = str(text)
    raw = text.encode("utf-8", errors="replace")
    if len(raw) > max_bytes:
        text = raw[:max_bytes].decode("utf-8", errors="replace")
        text += "\n...[output truncated at byte cap]"
    if len(text) > max_chars:
        text = text[:max_chars] + "\n...[output truncated at char cap]"
    return text


# ══════════════════════════════════════════════════════════════════════════════
# Same-file serialization — port of lock_path_for_args
# ══════════════════════════════════════════════════════════════════════════════

_PATH_KEYS = ("file_path", "path", "target_file")

_PATH_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _path_lock(path: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _PATH_LOCKS.get(path)
        if lock is None:
            lock = threading.Lock()
            _PATH_LOCKS[path] = lock
        return lock


def lock_path_for_args(tool_name: str, args: dict):
    """Context manager serializing same-file tool calls.

    Port of lock_path_for_args: a per-path mutex is held for the
    duration of the call when the args carry a file path.
    """
    path = ""
    if isinstance(args, dict):
        for key in _PATH_KEYS:
            if args.get(key):
                path = str(args[key])
                break
    if not path:
        return _null_context()
    return _path_lock(path)


class _null_context:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


# ══════════════════════════════════════════════════════════════════════════════
# Parallel execution — FuturesOrdered port (same-file calls serialized)
# ══════════════════════════════════════════════════════════════════════════════

def run_tool_calls(calls: list, execute: Callable,
                   *, parallel: bool = False) -> list:
    """Execute tool calls; in-order results.

    Rust semantics: all calls run concurrently EXCEPT same-file calls,
    which are serialized behind the per-path lock.
    """
    if not calls:
        return []
    if not parallel or len(calls) < 2:
        return [execute(call) for call in calls]

    import concurrent.futures

    def worker(call):
        name = call.get("name", call.get("tool", "")) \
            if isinstance(call, dict) else getattr(call, "name", "")
        args = call.get("args", call.get("arguments", {})) \
            if isinstance(call, dict) else getattr(call, "args", {})
        with lock_path_for_args(name, args or {}):
            return execute(call)

    with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(len(calls), 8)) as pool:
        futures = [pool.submit(worker, call) for call in calls]
        return [f.result() for f in futures]


# ══════════════════════════════════════════════════════════════════════════════
# Tool run result — port of ToolRunResult
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ToolRunResult:
    """Port of ToolRunResult {output, prompt_text}."""
    output: str = ""
    prompt_text: str = ""
    notifications: list = field(default_factory=list)
    is_error: bool = False
    duration_ms: float = 0.0

    @property
    def content_for_model(self) -> str:
        """The prompt text fed back to the model (may carry system
        reminders appended by the bridge)."""
        return self.prompt_text or self.output

    def to_dict(self) -> dict:
        return {"output": self.output, "prompt_text": self.prompt_text,
                "is_error": self.is_error, "duration_ms": self.duration_ms}
