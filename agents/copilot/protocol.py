# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/copilot/protocol.py — Chat parts protocol (VS Code port)

Port of:
  vscode-main/.../chat/common/languageModels.ts   — IChatMessage parts
  vscode-main/.../chat/common/chatService/chatService.ts — request/response,
      tool invocation state machine, ConfirmedReason
  vscode-main/.../chat/common/model/chatModel.ts  — response progress

Message shapes:

  IChatMessage {role, content: parts[]}
  parts: text | tool_use | tool_result | thinking | image

The tool invocation state machine (chatService.ts IChatToolInvocation):

  Streaming → WaitingForConfirmation → Executing
           ↘ Cancelled                     ↘ WaitingForPostApproval
                                               ↘ Completed

acceptResponseProgress routes parts like the model's acceptResponseProgress
(usage → usage counter, tool invocations → state, etc.).
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional


# ══════════════════════════════════════════════════════════════════════════════
# Message parts — port of languageModels.ts
# ══════════════════════════════════════════════════════════════════════════════

class ChatMessageRole(Enum):
    System = "system"
    User = "user"
    Assistant = "assistant"


@dataclass
class TextPart:
    type: str = "text"
    value: str = ""


@dataclass
class ThinkingPart:
    type: str = "thinking"
    value: str = ""
    id: Optional[str] = None
    metadata: dict = field(default_factory=dict)


@dataclass
class ImagePart:
    type: str = "image_url"
    mime_type: str = "image/png"
    data: str = ""          # base64 or URI


@dataclass
class ToolUsePart:
    type: str = "tool_use"
    name: str = ""
    toolCallId: str = field(default_factory=lambda: str(uuid.uuid4())[:12])
    parameters: Any = None


@dataclass
class ToolResultPart:
    type: str = "tool_result"
    toolCallId: str = ""
    value: str = ""          # rendered text (prompt-tsx flattened)
    is_error: bool = False


MessagePart = TextPart | ThinkingPart | ImagePart | ToolUsePart | ToolResultPart


@dataclass
class ChatMessage:
    """Port of IChatMessage."""
    role: ChatMessageRole
    content: list = field(default_factory=list)
    name: Optional[str] = None

    @classmethod
    def user(cls, text: str) -> "ChatMessage":
        return cls(ChatMessageRole.User, [TextPart(value=text)])

    @classmethod
    def assistant(cls, parts: Optional[list] = None,
                  text: str = "") -> "ChatMessage":
        content = list(parts or [])
        if text:
            content.append(TextPart(value=text))
        return cls(ChatMessageRole.Assistant, content)

    @classmethod
    def system(cls, text: str) -> "ChatMessage":
        return cls(ChatMessageRole.System, [TextPart(value=text)])

    def tool_uses(self) -> list[ToolUsePart]:
        return [p for p in self.content if isinstance(p, ToolUsePart)]

    def text(self) -> str:
        return "".join(p.value for p in self.content
                       if isinstance(p, TextPart))

    # ── OpenAI wire conversion (what our provider expects) ──────────────

    def to_openai(self) -> dict:
        text_parts = [p.value for p in self.content
                      if isinstance(p, TextPart)]
        tool_calls = []
        for p in self.content:
            if isinstance(p, ToolUsePart):
                tool_calls.append({
                    "id": p.toolCallId,
                    "type": "function",
                    "function": {"name": p.name,
                                 "arguments": json.dumps(p.parameters
                                                          or {})},
                })
        msg: dict = {"role": self.role.value,
                     "content": "".join(text_parts) or None}
        if tool_calls:
            msg["tool_calls"] = tool_calls
        if self.role == ChatMessageRole.User:
            tool_results = [p for p in self.content
                            if isinstance(p, ToolResultPart)]
            if tool_results and not text_parts:
                # OpenAI requires each tool result as its own message
                msg["content"] = tool_results[0].value
        return msg


def message_to_openai_list(messages: list) -> list:
    """Flatten parts-based messages to the OpenAI wire format.

    A User message carrying N tool results becomes N `tool` messages
    (OpenAI semantics); everything else maps 1:1.
    """
    out: list = []
    for msg in messages:
        tool_results = [p for p in msg.content
                        if isinstance(p, ToolResultPart)]
        if msg.role == ChatMessageRole.User and tool_results:
            for tr in tool_results:
                out.append({"role": "tool",
                            "tool_call_id": tr.toolCallId,
                            "content": tr.value})
            text = "".join(p.value for p in msg.content
                           if isinstance(p, TextPart))
            if text:
                out.append({"role": "user", "content": text})
        else:
            out.append(msg.to_openai())
    return out


# ══════════════════════════════════════════════════════════════════════════════
# Confirmation — port of ConfirmedReason / ToolConfirmKind
# ══════════════════════════════════════════════════════════════════════════════

class ToolConfirmKind(Enum):
    ConfirmationNotNeeded = "confirmationNotNeeded"
    Denied = "denied"
    Skipped = "skipped"
    Setting = "setting"           # via a persisted setting
    LmServicePerTool = "lmServicePerTool"   # session/workspace/profile scope
    UserAction = "userAction"     # user clicked approve/deny (or custom button)
    Cancelled = "cancelled"


@dataclass
class ConfirmedReason:
    kind: ToolConfirmKind
    reason: Optional[str] = None
    selected_button: Optional[str] = None

    @property
    def is_denied(self) -> bool:
        return self.kind in (ToolConfirmKind.Denied,
                             ToolConfirmKind.Cancelled)


DENIED = ConfirmedReason(ToolConfirmKind.Denied, "denied")
CONFIRMATION_NOT_NEEDED = ConfirmedReason(
    ToolConfirmKind.ConfirmationNotNeeded)


@dataclass
class ToolConfirmationMessages:
    """Port of IToolConfirmationMessages."""
    title: Optional[str] = None       # title set ⇒ confirmation required
    message: Optional[str] = None
    disclaimer: Optional[str] = None
    approval_reason: Optional[str] = None
    allow_auto_confirm: bool = True
    confirmation_not_needed_reason: Optional[str] = None
    custom_options: list = field(default_factory=list)
    # (label, kind) tuples — Approve / Deny options

    @property
    def requires_confirmation(self) -> bool:
        return self.title is not None


# ══════════════════════════════════════════════════════════════════════════════
# Tool invocation — port of the IChatToolInvocation state machine
# ══════════════════════════════════════════════════════════════════════════════

class InvocationStateKind(Enum):
    Streaming = "streaming"
    WaitingForConfirmation = "waitingForConfirmation"
    Executing = "executing"
    WaitingForPostApproval = "waitingForPostApproval"
    Completed = "completed"
    Cancelled = "cancelled"
    Errored = "errored"


class ToolInvocation:
    """A single tool call's lifecycle (chatService.ts state machine)."""

    def __init__(self, call_id: str, tool_id: str,
                 parameters: dict,
                 tool_display_name: str = "",
                 context: Optional[dict] = None,
                 request_id: str = ""):
        self.call_id = call_id
        self.tool_id = tool_id
        self.parameters = dict(parameters or {})
        self.tool_display_name = tool_display_name or tool_id
        self.context = dict(context or {})
        self.request_id = request_id
        self._lock = threading.Lock()
        self._state = InvocationStateKind.Streaming
        self._confirmation_messages: Optional[ToolConfirmationMessages] = None
        self._confirmed: Optional[ConfirmedReason] = None
        self._progress: list = []               # (message, 0-1 progress)
        self._result: Optional["ToolResult"] = None
        self._result_details: dict = {}
        self._input_so_far = ""
        self.started_at = time.time()

    # ── state ───────────────────────────────────────────────────────────

    @property
    def state(self) -> InvocationStateKind:
        with self._lock:
            return self._state

    def _transition(self, new_state: InvocationStateKind) -> None:
        with self._lock:
            self._state = new_state

    @property
    def confirmation_messages(self) -> Optional[ToolConfirmationMessages]:
        return self._confirmation_messages

    @property
    def confirmed(self) -> Optional[ConfirmedReason]:
        return self._confirmed

    @property
    def result(self) -> Optional["ToolResult"]:
        return self._result

    @property
    def is_complete(self) -> bool:
        return self.state in (InvocationStateKind.Completed,
                              InvocationStateKind.Cancelled,
                              InvocationStateKind.Errored)

    @property
    def is_confirmation_pending(self) -> bool:
        return self.state == InvocationStateKind.WaitingForConfirmation

    # ── protocol methods (mirrors the TS interface) ─────────────────────

    def set_confirmation_messages(self, msgs: ToolConfirmationMessages) -> None:
        self._confirmation_messages = msgs
        if msgs.requires_confirmation:
            self._transition(InvocationStateKind.WaitingForConfirmation)

    def confirm(self, reason: ConfirmedReason) -> None:
        """Approve or deny the invocation (awaitConfirmation resolves)."""
        self._confirmed = reason
        if reason.is_denied:
            self._transition(InvocationStateKind.Cancelled)
        else:
            self._transition(InvocationStateKind.Executing)

    def start_execution(self) -> None:
        if self.state in (InvocationStateKind.WaitingForConfirmation,
                          InvocationStateKind.Streaming):
            self._transition(InvocationStateKind.Executing)

    def report_progress(self, message: str, progress: Optional[float] = None) -> None:
        self._progress.append((message, progress))

    def set_result(self, result: "ToolResult",
                   details: Optional[dict] = None) -> None:
        self._result = result
        self._result_details = details or {}
        if result.is_error:
            self._transition(InvocationStateKind.Errored)
        else:
            self._transition(InvocationStateKind.Completed)

    def cancel(self) -> None:
        self._confirmed = ConfirmedReason(ToolConfirmKind.Cancelled)
        self._transition(InvocationStateKind.Cancelled)

    @property
    def content_for_model(self) -> str:
        """The string fed back to the model (ToolResult content)."""
        if self._result is None:
            if self._confirmed is not None and self._confirmed.is_denied:
                return f"[DENIED] The user denied this tool call."
            return "[PENDING]"
        return self._result.content_text()

    def to_dict(self) -> dict:
        return {
            "callId": self.call_id,
            "toolId": self.tool_id,
            "toolName": self.tool_display_name,
            "parameters": self.parameters,
            "state": self.state.value,
            "confirmed": (self._confirmed.kind.value
                          if self._confirmed else None),
            "progress": list(self._progress),
            "requestId": self.request_id,
        }


# ══════════════════════════════════════════════════════════════════════════════
# Tool result — port of IToolResult
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ToolResultContentPart:
    """One IToolResult content entry."""
    kind: str = "text"           # text | data
    value: Any = ""
    title: Optional[str] = None

    def to_openai_text(self) -> str:
        if self.kind == "text":
            return str(self.value)
        if self.kind == "data":
            data = self.value if isinstance(self.value, dict) else {}
            return json.dumps(data, ensure_ascii=False)
        return ""


@dataclass
class ToolResult:
    """Port of IToolResult."""
    content: list = field(default_factory=list)   # ToolResultContentPart[]
    tool_result_message: Optional[str] = None
    tool_result_error: Optional[str] = None
    tool_specific_data: Optional[dict] = None
    confirm_results: bool = False
    tool_metadata: dict = field(default_factory=dict)

    @classmethod
    def text(cls, value: str, *, title: Optional[str] = None,
             is_error: bool = False, tool_specific_data: Optional[dict] = None,
             ) -> "ToolResult":
        return cls(content=[ToolResultContentPart(kind="text", value=value,
                                                 title=title)],
                   tool_result_error=(value if is_error else None),
                   tool_specific_data=tool_specific_data)

    @property
    def is_error(self) -> bool:
        return bool(self.tool_result_error)

    def content_text(self) -> str:
        return "\n".join(p.to_openai_text() for p in self.content)


# ══════════════════════════════════════════════════════════════════════════════
# Chat request / response models — port of chatService.ts + chatModel.ts
# ══════════════════════════════════════════════════════════════════════════════

class ResponseModelState(Enum):
    Started = "started"
    InProgress = "inProgress"
    Complete = "complete"
    Error = "error"
    Canceled = "canceled"


@dataclass
class ChatRequestModel:
    """One user request + its response (IChatRequestModel)."""
    id: str = field(default_factory=lambda: f"request_{uuid.uuid4().hex[:12]}")
    message: str = ""
    agent_id: Optional[str] = None
    slash_command: Optional[str] = None
    mode_kind: Optional[Any] = None            # ChatModeKind
    variables: list = field(default_factory=list)   # attachments/references
    model_id: Optional[str] = None
    user_selected_tools: dict = field(default_factory=dict)
    attempt: int = 1
    response: Optional["ChatResponseModel"] = None
    timestamp: float = field(default_factory=time.time)
    request_timestamp: float = field(default_factory=time.time)

    def __post_init__(self):
        if self.response is None:
            self.response = ChatResponseModel()


@dataclass
class ChatResponseModel:
    """The response side of one request (IChatResponseModel)."""
    parts: list = field(default_factory=list)   # IChatProgressResponseContent
    state: ResponseModelState = ResponseModelState.Started
    result: Optional[dict] = None
    usage: dict = field(default_factory=dict)   # prompt/completion/total
    followups: list = field(default_factory=list)
    final_markdown: str = ""
    tool_invocations: dict = field(default_factory=dict)  # callId → ToolInvocation
    _lock: threading.Lock = field(default_factory=threading.Lock)

    # ── observables (the TS side uses observables; we use flags) ────────

    @property
    def is_complete(self) -> bool:
        return self.state in (ResponseModelState.Complete,
                              ResponseModelState.Error,
                              ResponseModelState.Canceled)

    def accept_response_progress(self, progress: dict, quiet: bool = False) -> None:
        """Port of ChatModel.acceptResponseProgress routing."""
        kind = progress.get("kind", "markdownContent")
        with self._lock:
            if self.is_complete:
                raise RuntimeError(
                    "acceptResponseProgress: adding progress to a completed "
                    "response")
            if kind == "usage":
                self.usage.update(progress.get("data", {}))
            elif kind == "toolInvocation":
                inv: ToolInvocation = progress["invocation"]
                self.tool_invocations[inv.call_id] = inv
            self.parts.append(progress)
            if kind in ("markdownContent", "markdown", "text"):
                self.final_markdown += str(progress.get("content", ""))

    def complete(self) -> None:
        with self._lock:
            if self.state not in (ResponseModelState.Error,
                                  ResponseModelState.Canceled):
                self.state = ResponseModelState.Complete

    def set_result(self, result: dict) -> None:
        self.result = result

    def set_error(self, message: str) -> None:
        with self._lock:
            self.state = ResponseModelState.Error
            self.result = {"errorDetails": {"message": message}}

    def to_openai_history(self) -> list:
        """The user-visible parts flattened to OpenAI messages."""
        out: list = []
        text = ""
        for part in self.parts:
            if part.get("kind") in ("markdownContent", "text"):
                text += str(part.get("content", ""))
        if text.strip():
            out.append({"role": "assistant", "content": text})
        return out


# ══════════════════════════════════════════════════════════════════════════════
# Task / plan content (tool-specific data)
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class TodoEntry:
    id: str = ""
    label: str = ""
    status: str = "pending"      # pending | inProgress | completed

    def to_dict(self) -> dict:
        return {"id": self.id, "label": self.label, "status": self.status}


class TodoList:
    """IChatTodoListContent state (manage_todo_list tool)."""

    def __init__(self):
        self._todos: list[TodoEntry] = []
        self._lock = threading.Lock()

    def add(self, label: str) -> TodoEntry:
        entry = TodoEntry(id=f"todo_{uuid.uuid4().hex[:8]}", label=label)
        with self._lock:
            self._todos.append(entry)
        return entry

    def update(self, todo_id: str, *, label: Optional[str] = None,
               status: Optional[str] = None) -> Optional[TodoEntry]:
        with self._lock:
            for entry in self._todos:
                if entry.id == todo_id:
                    if label is not None:
                        entry.label = label
                    if status is not None:
                        entry.status = status
                    return entry
        return None

    def remove(self, todo_id: str) -> bool:
        with self._lock:
            for i, entry in enumerate(self._todos):
                if entry.id == todo_id:
                    del self._todos[i]
                    return True
        return False

    def list(self) -> list[TodoEntry]:
        with self._lock:
            return list(self._todos)

    def to_dict(self) -> dict:
        return {"kind": "todoList",
                "todos": [t.to_dict() for t in self.list()]}


def combination_key(tool_id: str, parameters: dict) -> str:
    """Port of computeCombinationKey — SHA-256 of tool+params."""
    raw = f"{tool_id}:{json.dumps(parameters, sort_keys=True, default=str)}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return f"{tool_id}:combination:{digest}"
