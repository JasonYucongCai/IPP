# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/copilot/engine.py — Copilot engine (VS Code chat integration port)

The engine is now the platform's realization of the VS Code Copilot
integration, following the architecture mapped from vscode-main:

  chatService/chatServiceImpl  →  ChatRequestModel + ChatResponseModel per
                                  turn (request_id, response parts, usage)
  common/requestParser         →  @agent /command #tool parsing
  common/participants         →  ChatAgentService (agents.py) — the engine
                                  registers the core "copilot" agent
  common/tools                →  LanguageModelToolsService (tools_service.py)
                                  with the Streaming → WaitingForConfirmation
                                  → Executing → Completed state machine,
                                  per-model tool filtering, built-in tools
                                  (builtin_tools.py) and platform tools
  tools/languageModelToolsConfirmationService → confirmation_service.py
                                  (session grants, combination keys)
  common/editing/chatEditingService → edit_session.py — edits flow through
                                  a ChatEditingSession with snapshots,
                                  keep/undo, and per-request diffs
  common/promptSyntax         →  prompt_files.py — automatic instructions
                                  (.instructions.md/.skill.md) injected
                                  into the system prompt
  common/chatSelectedModel    →  model_selection.py — per-location model

The public surface (chat, chat_stream, run_task, reset, tool_count,
total_tokens_used, messages) is unchanged so the web UI, CLI and the
IPP executor keep working. New control surface: steer(), abort(),
confirm_tool(), run_subagent(), agent_service / tools_service /
edit_session / builtin_state.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Generator, Optional

from .prompt_assembler import PromptAssembler, PromptContext
from .hooks import HookSystem, HookContext, HookResult
from .autopilot import AutopilotController
from .summarizer import ContextSummarizer

from agents.copilot.agents import (ChatAgentData, ChatAgentImplementation,
                                   ChatAgentLocation, ChatAgentRequest,
                                   ChatAgentResult, ChatAgentService,
                                   get_agent_service)
from agents.copilot.builtin_tools import (BuiltinToolState,
                                          register_builtin_tools)
from agents.copilot.confirmation_service import ToolConfirmationService
from agents.copilot.edit_session import ChatEditingSession
from agents.copilot.modes import (ChatModeKind, ChatPermissionLevel,
                                  parse_permission_level)
from agents.copilot.model_selection import get_model_selection
from agents.copilot.prompt_files import compute_automatic_instructions
from agents.copilot.protocol import (ChatRequestModel, ChatResponseModel,
                                     ConfirmedReason, ToolConfirmKind,
                                     ToolInvocation)
from agents.copilot.request_parser import (parse_chat_request,
                                           strip_agent_prefix)
from agents.copilot.tools_service import (LanguageModelToolsService, ToolData,
                                          ToolImpl, get_tools_service)

logger = logging.getLogger("codex.engine")

CORE_AGENT_ID = "copilot"


# ── Data Types (pre-port surface kept) ─────────────────────────────────

class ApprovalDecision(Enum):
    APPROVED = "approved"
    APPROVED_FOR_SESSION = "approved_for_session"
    DENIED = "denied"
    PENDING = "pending"


class AgentMode(Enum):
    ASK = "ask"
    EDIT = "edit"
    AGENT = "agent"
    PLAN = "plan"


@dataclass
class ToolCallEvent:
    """Streaming event emitted during agent execution.

    New VS Code-style kinds (ignored gracefully by older UIs):
    todo, plan_review, elicitation, confirmation, edit, token_budget.
    """
    type: str
    tool: Optional[str] = None
    args: Optional[dict] = None
    content: Optional[str] = None
    rounds: Optional[int] = None
    usage: Optional[dict] = None
    timestamp: Optional[str] = None
    error: Optional[str] = None
    decision: Optional[ApprovalDecision] = None
    tool_call_id: str = ""
    # Port extensions:
    data: Optional[dict] = None           # tool-specific data (todo/plan/...)
    request_id: str = ""

    def to_dict(self) -> dict:
        d = {"type": self.type}
        if self.tool:
            d["tool"] = self.tool
        if self.args:
            d["args"] = self.args
        if self.content:
            d["content"] = self.content
        if self.rounds is not None:
            d["rounds"] = self.rounds
        if self.usage:
            d["usage"] = self.usage
        if self.error:
            d["error"] = self.error
        if self.data:
            d["data"] = self.data
        return d


@dataclass
class TurnContext:
    """Per-turn state tracking (pre-port surface kept)."""
    turn_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    started_at: float = field(default_factory=time.time)
    tools_called: list[str] = field(default_factory=list)
    tokens_used: int = 0
    approvals: OrderedDict = field(default_factory=OrderedDict)
    rounds_used: int = 0
    edits_made: int = 0


_MODE_TO_KIND = {
    AgentMode.ASK: ChatModeKind.Ask,
    AgentMode.EDIT: ChatModeKind.Edit,
    AgentMode.AGENT: ChatModeKind.Agent,
    AgentMode.PLAN: ChatModeKind.Plan,
}

# Edit tools that flow through the chat editing session
EDIT_TOOL_NAMES = ("write_file", "create_file", "replace_string",
                   "apply_patch", "multi_replace_string", "create_directory")


# ══════════════════════════════════════════════════════════════════════════════
# CodexEngine — the Copilot chat integration
# ══════════════════════════════════════════════════════════════════════════════

class CodexEngine:
    """Enhanced agentic coding engine with the VS Code Copilot architecture.

    Usage (backward-compatible with original CodexEngine):
        engine = CodexEngine(model="deepseek-v4-flash")
        engine.chat("Write a Python script to sort a CSV file")
        for event in engine.chat_stream("Explain this code"):
            print(event.type, event.tool, event.content)
    """

    MAX_TOOL_ROUNDS: int = 15
    COMPACT_THRESHOLD: int = 150_000
    MAX_CONTEXT: int = 1_000_000
    TRUNCATE_OLD_TOOL_CHARS: int = 300
    CURRENT_ROUND_MAX_RESULT_CHARS: int = 20_000
    DEFAULT_MODE: AgentMode = AgentMode.AGENT

    def __init__(
        self,
        model: Optional[str] = None,
        tools: Optional[list] = None,
        mode: AgentMode = AgentMode.AGENT,
        autopilot: bool = False,
        *,
        workspace_root: str = "",
        location: str = "panel",
        permission_level: Any = None,
        confirmation_handler: Optional[Callable] = None,
    ):
        # ── LLM Provider (lazy) ────────────────────────────────────
        self._model_id = model
        self._llm_provider = None

        # ── Tool system ────────────────────────────────────────────
        self._tool_registry = None
        self._tool_filter: Optional[set[str]] = None
        self._cached_tool_defs: Optional[list[dict]] = None

        # ── Conversation state ─────────────────────────────────────
        self.messages: list[dict] = []
        self._session_approvals: OrderedDict = OrderedDict()
        self._session_tokens: int = 0
        self._turn: Optional[TurnContext] = None
        self._rounds_used: int = 0

        # ── Mode / permission (ChatModeKind + ChatPermissionLevel) ──
        self.mode: AgentMode = mode
        # Autopilot continuation must ONLY run when autopilot is
        # explicitly enabled — otherwise every agent-mode answer gets
        # nudged onward and the agent chases phantom work.
        self._autopilot_enabled = bool(autopilot)
        if autopilot:
            self.mode = AgentMode.AGENT
        self.permission_level = (parse_permission_level(permission_level)
                                 or (ChatPermissionLevel.Autopilot
                                     if autopilot
                                     else ChatPermissionLevel.Default))
        self.location = location
        self.workspace_root = workspace_root or self._get_workspace_root()

        # ── Legacy sub-systems (kept) ──────────────────────────────
        self.prompt_assembler = PromptAssembler()
        self.hooks = HookSystem()
        self.autopilot = AutopilotController()
        self.summarizer = ContextSummarizer()

        # ── VS Code architecture subsystems ─────────────────────────
        self.agent_service: ChatAgentService = get_agent_service()
        self.tools_service: LanguageModelToolsService = get_tools_service()
        self.confirmations = ToolConfirmationService()
        self.builtin_state = BuiltinToolState()
        self.edit_session = ChatEditingSession(
            session_id=str(uuid.uuid4())[:8],
            workspace_root=self.workspace_root)
        self.model_selection = get_model_selection()

        # ── Control surface (steering — ChatModel Steering queue) ──
        self._pending_steer: list[str] = []
        self._abort_requested: bool = False
        self._current_request: Optional[ChatRequestModel] = None
        self._pending_confirmations: dict[str, ToolInvocation] = {}

        # ── MCP ────────────────────────────────────────────────────
        self._mcp_tools: list[dict] = []
        self._mcp_processes: dict[str, Any] = {}

        # ── Config ─────────────────────────────────────────────────
        self._verbose: bool = True
        self._temperature: float = 0.3
        self._max_tokens: int = 4096

        # ── Service wiring ─────────────────────────────────────────
        self.tools_service.set_permission_level(self.permission_level)
        self.tools_service.set_confirmation_handler(
            confirmation_handler or self._default_confirmation_handler)
        self._register_core_agent()
        self._ensure_tools_registered()

    # ══════════════════════════════════════════════════════════════════
    # Architecture wiring (one-time per process)
    # ══════════════════════════════════════════════════════════════════

    _TOOLS_REGISTERED = False
    _BUILTINS_REGISTERED = False

    def _register_core_agent(self) -> None:
        """Register the core 'copilot' agent (ChatAgentService port)."""
        if self.agent_service.has_agent(CORE_AGENT_ID):
            return
        self.agent_service.register_agent(ChatAgentData(
            id=CORE_AGENT_ID, name="copilot",
            full_name="GitHub Copilot",
            description="The default Copilot agent for coding tasks",
            is_default=True, is_core=True,
            locations=[ChatAgentLocation.Panel,
                       ChatAgentLocation.EditorInline,
                       ChatAgentLocation.Terminal],
            modes=list(_MODE_TO_KIND.values()),
            slash_commands=[],
        ))

    def _ensure_tools_registered(self) -> None:
        """Register platform + built-in tools once into the shared service."""
        if not CodexEngine._TOOLS_REGISTERED:
            self._register_platform_tools()
            CodexEngine._TOOLS_REGISTERED = True
        if not CodexEngine._BUILTINS_REGISTERED:
            register_builtin_tools(self.tools_service)
            CodexEngine._BUILTINS_REGISTERED = True

    def _register_platform_tools(self) -> None:
        """Wrap the FULL global tool registry as ToolData entries.

        Definitions come from the global ToolRegistry (the same 110
        tools the UI reports); EXECUTION still routes through the
        tools.mcp IPP node (guardrail envelope, Invariant I2).
        """
        try:
            from tools.copilot.tool_registry import get_tool_registry
            reg = get_tool_registry()
            definitions = reg.get_all_definitions(self._model_id or "")
        except Exception as e:
            logger.debug("global registry unavailable (%s), falling back", e)
            from tools.codex import TOOLS
            definitions = TOOLS

        for definition in definitions:
            fn = definition.get("function", {})
            name = fn.get("name", "")
            if not name or self.tools_service.get_tool(name):
                continue
            self.tools_service.register_tool(ToolData(
                id=name, source="extension", display_name=name,
                model_description=fn.get("description", f"Tool {name}"),
                user_description=fn.get("description", ""),
                input_schema=fn.get("parameters",
                                    {"type": "object", "properties": {}}),
            ), ToolImpl(self._execute_platform_tool))

    @staticmethod
    def _execute_platform_tool(invocation: ToolInvocation,
                               progress=None, token=None):
        """Execute a platform tool through the tools.mcp IPP guardrail."""
        from agents.copilot.protocol import ToolResult
        try:
            from ipp.api import execute as _ipp_execute
            result = _ipp_execute("tools.mcp", {
                "operation": "execute",
                "data": {"tool_name": invocation.tool_id,
                         "arguments": invocation.parameters},
            })
            out = str(getattr(result, "output", {}).get("result", "") or "")
            return ToolResult.text(out)
        except Exception as e:
            return ToolResult.text(
                f"[ERROR] Tool '{invocation.tool_id}' failed: {e}",
                is_error=True)

    # ══════════════════════════════════════════════════════════════════
    # Confirmation (headless + interactive)
    # ══════════════════════════════════════════════════════════════════

    def _default_confirmation_handler(self, invocation: ToolInvocation):
        """Headless gate: auto-approve levels bypass; anything requiring
        confirmation is denied unless an interactive handler exists."""
        level = self.permission_level
        if level.is_auto_approve_level():
            return ConfirmedReason(ToolConfirmKind.ConfirmationNotNeeded,
                                   reason="auto-approved")
        grant = self.confirmations.get_pre_confirm_action(invocation)
        if grant is not None:
            return grant
        # Park the invocation for the UI (confirm_tool can resolve it)
        self._pending_confirmations[invocation.call_id] = invocation
        logger.warning("tool %s requires confirmation; headless deny",
                       invocation.tool_id)
        return ConfirmedReason(ToolConfirmKind.Denied, reason="headless")

    def confirm_tool(self, call_id: str, approve: bool = True,
                     remember_session: bool = False) -> bool:
        """Resolve a pending confirmation (the UI's Approve/Deny button)."""
        invocation = self._pending_confirmations.get(call_id)
        if invocation is None:
            return False
        if approve and remember_session:
            reason = self.confirmations.approve_for_session(invocation)
        else:
            reason = (ConfirmedReason(ToolConfirmKind.UserAction)
                      if approve else ConfirmedReason(ToolConfirmKind.Denied))
        invocation.confirm(reason)
        del self._pending_confirmations[call_id]
        return True

    def _answer_questions_headless(self, questions: list) -> dict:
        return {q.get("header", f"q{i}"): "" for i, q in enumerate(questions)}

    def _approve_plan_headless(self, plan: dict) -> dict:
        return {"action": (plan.get("actions") or [{"id": "approve"}])[0]
                .get("id", "approve"), "feedback": ""}

    def _confirm_headless(self, title: str, message: str, options: list) -> str:
        return "denied (headless)"

    # ══════════════════════════════════════════════════════════════════
    # LLM Provider (lazy) — pre-port kept
    # ══════════════════════════════════════════════════════════════════

    @property
    def llm(self):
        if self._llm_provider is None:
            from LLMs.ipp_executor import IPPProvider
            self._llm_provider = IPPProvider(model=self._model_id)
        return self._llm_provider

    @property
    def tool_registry(self):
        if self._tool_registry is None:
            from tools.ipp_executor import get_tool_registry
            self._tool_registry = get_tool_registry()
        return self._tool_registry

    # ══════════════════════════════════════════════════════════════════
    # Public API (backward-compatible)
    # ══════════════════════════════════════════════════════════════════

    def reset(self) -> None:
        """Clear all session state."""
        self.messages.clear()
        self._session_approvals.clear()
        self._session_tokens = 0
        self._turn = None
        self._rounds_used = 0
        self._cached_tool_defs = None
        self._pending_steer.clear()
        self._abort_requested = False
        self._pending_confirmations.clear()
        self.autopilot.reset()
        self.summarizer.reset()
        self.builtin_state.reset()
        self.confirmations.reset()
        logger.debug("Engine reset")

    def chat(self, message: str, verbose: bool = True) -> str:
        """Send a message and return the final response text (blocking)."""
        self._verbose = verbose
        final_text = ""
        for event in self.chat_stream(message):
            if event.type == "text":
                final_text += (event.content or "")
        return final_text

    def run_task(self, task: str, verbose: bool = True) -> str:
        """Run a complete task from scratch: reset + chat."""
        self.reset()
        return self.chat(task, verbose=verbose)

    # ══════════════════════════════════════════════════════════════════
    # Control surface (VS Code steering / yield)
    # ══════════════════════════════════════════════════════════════════

    def steer(self, content: str) -> None:
        """Steer the running turn — drained between model rounds
        (ChatModel Steering queue)."""
        self._pending_steer.append(content)

    def abort(self) -> None:
        """Request turn interruption (cancelRequest)."""
        self._abort_requested = True
        if self._current_request is not None:
            self.tools_service.cancel_tool_calls_for_request(
                self._current_request.id)

    # ── Sub-agents (runSubagent tool port) ─────────────────────────────

    def run_subagent(self, name: str, prompt: str, depth: int = 1) -> Any:
        """Launch an isolated sub-agent turn. Returns a SubagentResult-like
        object (output, error) or a plain string."""
        from types import SimpleNamespace
        engine = CodexEngine(model=self._model_id, mode=AgentMode.AGENT,
                             workspace_root=self.workspace_root)
        try:
            output = engine.run_task(prompt)
            return SimpleNamespace(name=name, output=output, error=None,
                                   ok=True)
        except Exception as e:
            return SimpleNamespace(name=name, output="", error=str(e),
                                   ok=False)

    # ══════════════════════════════════════════════════════════════════
    # The Core Loop (streaming) — the Copilot chat request flow
    # ══════════════════════════════════════════════════════════════════

    def chat_stream(self, user_message: str) -> Generator[ToolCallEvent, None, None]:
        """The Copilot agentic loop — the VS Code chat request flow.

        1. Parse the request (@agent /command #tool)
        2. Build the ChatRequestModel (request_id, agent, mode)
        3. Automatic instructions + system prompt
        4. Hooks (session_start, user_prompt_submit)
        5. Loop: steer drain → LLM → tool invocations (confirmation
           state machine) → tool results → repeat
        6. Edits flow through the ChatEditingSession (keep/undo)
        7. Built-in tools drive todo/plan/elicitation cards
        """
        self._abort_requested = False
        yield ToolCallEvent(type="start", content="Starting agent...")

        # ── Parse the request (requestParser port) ────────────────
        # Accept any @agent token syntactically; resolution happens
        # below (unknown agents produce an error like VS Code does).
        parsed = parse_chat_request(
            user_message,
            selected_agent=CORE_AGENT_ID)
        agent_part = parsed.agent_part
        agent_id = agent_part.value if agent_part else CORE_AGENT_ID
        slash_command = (parsed.subcommand_part.value
                         if parsed.subcommand_part else
                         (parsed.slash_command_part.value
                          if parsed.slash_command_part else None))
        if agent_part and not self.agent_service.has_agent(agent_id):
            yield ToolCallEvent(type="error",
                                error=f"Unknown agent: @{agent_id}")
            return
        prompt_text = strip_agent_prefix(parsed) or user_message

        # ── ChatRequestModel (chatServiceImpl._sendRequestAsync port) ──
        request = ChatRequestModel(
            message=prompt_text, agent_id=agent_id,
            slash_command=slash_command,
            mode_kind=_MODE_TO_KIND.get(self.mode, ChatModeKind.Agent),
            model_id=self._model_id)
        self._current_request = request

        # ── First message: system prompt + automatic instructions ──
        if not self.messages:
            system_prompt = self._build_system_prompt()
            instructions = compute_automatic_instructions(
                self.workspace_root, prompt_text=prompt_text)
            if not instructions.is_empty:
                system_prompt += "\n\n" + instructions.content
                yield ToolCallEvent(
                    type="memory",
                    content=f"Loaded {len(instructions.files)} "
                            "instruction file(s)")
            self.messages.append({"role": "system",
                                  "content": system_prompt})

        # ── session_start hook ─────────────────────────────────────
        if not self._turn:
            hook_ctx = HookContext(
                event=HookSystem.SESSION_START,
                session_id=str(uuid.uuid4())[:8],
                agent_name="copilot",
                mode=self.mode.value,
                messages=self.messages,
            )
            asyncio.run(self.hooks.execute(HookSystem.SESSION_START, hook_ctx))

        # ── Turn init ──────────────────────────────────────────────
        self._turn = TurnContext()
        self._rounds_used = 0
        self._truncate_old_tool_results()

        # ── Pre-compact ────────────────────────────────────────────
        if self.summarizer.needs_compaction(self.messages):
            self.messages = self.summarizer.compact(self.messages)
            yield ToolCallEvent(type="compaction", content="Context compacted")

        # ── user_prompt_submit hook ────────────────────────────────
        hook_ctx = HookContext(
            event=HookSystem.USER_PROMPT_SUBMIT, session_id="",
            mode=self.mode.value, messages=self.messages)
        result = asyncio.run(
            self.hooks.execute(HookSystem.USER_PROMPT_SUBMIT, hook_ctx))
        if result.injected_text:
            prompt_text = result.injected_text + "\n\n" + prompt_text

        # ── Record the user message ────────────────────────────────
        self.messages.append({"role": "user", "content": prompt_text})

        # ══════════════════════════════════════════════════════════════
        # MAIN TOOL-CALLING LOOP
        # ══════════════════════════════════════════════════════════════
        for round_idx in range(1, self.MAX_TOOL_ROUNDS + 1):
            self._rounds_used = round_idx
            self._turn.rounds_used = round_idx

            # ── Abort check ────────────────────────────────────────
            if self._abort_requested:
                yield ToolCallEvent(type="error", error="Turn interrupted")
                return

            # ── Steer drain (Steering queue) ───────────────────────
            while self._pending_steer:
                steer_text = self._pending_steer.pop(0)
                self.messages.append({"role": "user",
                                      "content": steer_text})

            # ── Mid-loop compaction ────────────────────────────────
            if self.summarizer.needs_compaction(self.messages):
                self.messages = self.summarizer.compact(self.messages)
                yield ToolCallEvent(type="compaction",
                                    content="Context compacted during loop")

            # ── Tool definitions (per-model filtering — tools service) ─
            model_metadata = {"id": self._model_id or "",
                              "vendor": "customendpoint",
                              "family": "deepseek"}
            enabled = self._tool_filter or None
            tool_defs = self.tools_service.get_openai_tool_defs(
                model_metadata, enabled_tools=enabled)

            # ── Validate messages (strip orphaned tool results) ────
            self._validate_messages()

            # ── Call LLM (streaming) ───────────────────────────────
            try:
                stream = self.llm.create_completion_stream(
                    messages=self.messages,
                    tools=tool_defs if tool_defs else None,
                    temperature=self._temperature,
                    max_tokens=self._max_tokens,
                )
                msg = None
                stream_usage = 0
                streamed_text = False
                try:
                    while True:
                        kind, data = next(stream)
                        if self._abort_requested:
                            break          # mid-stream abort
                        if kind == "text":
                            streamed_text = True
                            yield ToolCallEvent(type="text", content=data)
                        elif kind == "thinking":
                            yield ToolCallEvent(type="thinking", content=data)
                        elif kind == "usage":
                            stream_usage = data
                except StopIteration as e:
                    msg = e.value
                if msg is not None and msg.usage is None and stream_usage > 0:
                    msg._usage_total = stream_usage
                if self._abort_requested:
                    yield ToolCallEvent(type="error",
                                        error="Turn interrupted")
                    return
            except Exception as e:
                logger.exception("LLM call failed")
                yield ToolCallEvent(type="error", error=f"LLM call failed: {e}")
                break

            # ── Token tracking ─────────────────────────────────────
            if hasattr(msg, "usage") and msg.usage:
                used = msg.usage.total_tokens
                self._session_tokens += used
                self._turn.tokens_used += used
                yield ToolCallEvent(type="usage",
                                    usage={"tokens": used,
                                           "total": self._session_tokens})

            # ── Abort check (mid-turn — after the model returned) ──
            if self._abort_requested:
                yield ToolCallEvent(type="error", error="Turn interrupted")
                return

            if msg is None:
                yield ToolCallEvent(type="error",
                                    error="LLM returned empty response")
                break

            choice = msg.choices[0]

            # ══════════════════════════════════════════════════════════
            # TOOL CALLS — through the LanguageModelToolsService
            # ══════════════════════════════════════════════════════════
            if choice.message.tool_calls:
                assistant_msg = self._build_assistant_msg(choice.message)
                self.messages.append(assistant_msg)

                tool_results: list[tuple[str, str, str]] = []
                for tc in choice.message.tool_calls:
                    name = tc.function.name
                    try:
                        raw_args = json.loads(tc.function.arguments)
                    except json.JSONDecodeError:
                        raw_args = {}
                    self._turn.tools_called.append(name)

                    # ── beginToolCall → invocation state machine ───
                    invocation = self.tools_service.begin_tool_call(
                        tool_call_id=tc.id, tool_id=name,
                        parameters=raw_args, request_id=request.id,
                        context={"engine": self,
                                 "builtin_state": self.builtin_state})

                    yield ToolCallEvent(type="tool_call", tool=name,
                                        args=raw_args, tool_call_id=tc.id)

                    # ── Edits: snapshot before execution ───────────
                    edit_snapshot_paths = self._edit_paths_for(name, raw_args)
                    if edit_snapshot_paths:
                        self.edit_session.create_snapshot(
                            request.id, edit_snapshot_paths)

                    # ── invokeTool (confirmation gate inside) ───────
                    if invocation.is_confirmation_pending:
                        yield ToolCallEvent(
                            type="confirmation", tool=name,
                            tool_call_id=tc.id,
                            data=invocation.to_dict(),
                            request_id=request.id)
                    result = self.tools_service.invoke_tool(
                        invocation,
                        progress=lambda m, p: invocation.report_progress(
                            m, p))
                    content = result.content_text()
                    if result.tool_result_message:
                        content = result.tool_result_message
                    yield ToolCallEvent(type="tool_result", tool=name,
                                        content=content,
                                        tool_call_id=tc.id)

                    # ── Edits: mark external edits (Keep/Undo) ─────
                    if edit_snapshot_paths:
                        applied = self.edit_session.start_external_edits(
                            edit_snapshot_paths, request.id)
                        if applied:
                            self._turn.edits_made += 1
                            yield ToolCallEvent(
                                type="edit", tool=name,
                                data={"files": edit_snapshot_paths},
                                request_id=request.id)

                    # ── Built-in state cards → UI (IChatTodoListContent /
                    #    IChatPlanReview / IChatElicitationRequest) ───
                    if name == "manage_todo_list":
                        yield ToolCallEvent(
                            type="todo", tool=name,
                            data=self.builtin_state.todo_list.to_dict(),
                            request_id=request.id)
                    elif name == "vscode_reviewPlan" and \
                            self.builtin_state.plan_review is not None:
                        yield ToolCallEvent(
                            type="plan_review", tool=name,
                            data=self.builtin_state.plan_review.to_dict(),
                            request_id=request.id)
                    elif name == "vscode_askQuestions":
                        yield ToolCallEvent(
                            type="elicitation", tool=name,
                            data=self.builtin_state.snapshot(),
                            request_id=request.id)

                    tool_results.append((name, content, tc.id))

                # ── Tool results into the transcript ───────────────
                for tname, result_str, tc_id in tool_results:
                    if not result_str or not result_str.strip():
                        result_str = f"[Tool '{tname}' completed with no output]"
                    if len(result_str) > self.CURRENT_ROUND_MAX_RESULT_CHARS:
                        result_str = (
                            result_str[:self.CURRENT_ROUND_MAX_RESULT_CHARS]
                            + f"\n...[truncated at {self.CURRENT_ROUND_MAX_RESULT_CHARS} chars]")
                    self.messages.append({
                        "role": "tool", "tool_call_id": tc_id,
                        "content": result_str})

                # ── task_complete → stop the loop ──────────────────
                if self.builtin_state.task_completed is not None:
                    final_text = ("Task completed. "
                                  + (self.builtin_state.task_completed or ""))
                    yield ToolCallEvent(type="text", content=final_text)
                    self.messages.append({"role": "assistant",
                                          "content": final_text})
                    yield ToolCallEvent(type="done", usage={
                        "total_tokens": self._session_tokens,
                        "rounds": self._rounds_used})
                    self._finalize_request(request)
                    return final_text

                continue

            # ══════════════════════════════════════════════════════════
            # TEXT RESPONSE (no more tool calls)
            # ══════════════════════════════════════════════════════════
            final_text = choice.message.content or ""
            self.messages.append({"role": "assistant", "content": final_text})
            if not streamed_text and final_text:
                yield ToolCallEvent(type="text", content=final_text)

            # ── Stop hooks ─────────────────────────────────────────
            hook_ctx = HookContext(
                event=HookSystem.STOP, session_id="",
                mode=self.mode.value, messages=self.messages,
                tool_calls_this_turn=self._turn.tools_called,
                total_tool_rounds=self._rounds_used,
                tokens_used=self._session_tokens,
                final_response=final_text,
            )
            hook_result = asyncio.run(
                self.hooks.execute(HookSystem.STOP, hook_ctx))
            if hook_result.should_block:
                self.messages.append({"role": "user",
                                      "content": hook_result.block_reason})
                continue

            # ── Autopilot continuation (ONLY when autopilot is on) ─
            if self._autopilot_enabled and self.mode == AgentMode.AGENT:
                if self.autopilot.is_task_complete(final_text):
                    yield ToolCallEvent(type="done", usage={
                        "total_tokens": self._session_tokens})
                    self._finalize_request(request)
                    return final_text
                if self.autopilot.should_continue(self.messages, final_text):
                    continuation = self.autopilot.get_continuation_message()
                    self.messages.append({"role": "user",
                                          "content": continuation})
                    continue

            yield ToolCallEvent(type="done", usage={
                "total_tokens": self._session_tokens,
                "rounds": self._rounds_used})
            self._finalize_request(request)
            return final_text

        # ── Exhausted rounds ───────────────────────────────────────
        yield ToolCallEvent(
            type="error",
            error=f"Maximum tool rounds ({self.MAX_TOOL_ROUNDS}) exceeded. "
                  f"Please break this task into smaller steps.")

    # ══════════════════════════════════════════════════════════════════
    # Request finalization (chatServiceImpl completion port)
    # ══════════════════════════════════════════════════════════════════

    def _finalize_request(self, request: ChatRequestModel) -> None:
        if request.response is not None:
            request.response.complete()
            request.response.usage = {"total": self._session_tokens}
        self._current_request = None

    # ══════════════════════════════════════════════════════════════════
    # Edit-session helpers
    # ══════════════════════════════════════════════════════════════════

    @staticmethod
    def _edit_paths_for(name: str, args: dict) -> list:
        """The file(s) an edit tool will touch (for snapshots)."""
        if name not in EDIT_TOOL_NAMES:
            return []
        paths = []
        if name == "apply_patch":
            paths = [str(p) for p in (args.get("paths")
                                      or args.get("files") or [])]
        if not paths:
            for key in ("path", "file_path", "file"):
                if args.get(key):
                    paths.append(str(args[key]))
                    break
        if name == "create_directory":
            dir_path = args.get("path") or args.get("dirPath", "")
            paths = [os.path.join(dir_path, ".keep")]
        return [p for p in paths if p]

    # ── Prompt Building (pre-port kept) ──────────────────────────────

    def _build_system_prompt(self) -> str:
        ctx = PromptContext(
            mode=self.mode.value,
            workspace_root=self.workspace_root,
            model_name="DeepSeek V4",
            os_name=os.name,
            autopilot_enabled=(self.mode == AgentMode.AGENT),
        )
        prompt = self.prompt_assembler.build(ctx)
        # Ground the tool count — models hallucinate this otherwise.
        count = len(self.tools_service.get_tools())
        return (prompt.rstrip()
                + f"\n\nYou have access to exactly {count} tools. "
                  f"For simple conversational questions, answer directly "
                  f"without calling tools.")

    # ── Context Management (pre-port kept) ───────────────────────────

    def _truncate_old_tool_results(self) -> None:
        keep_recent = 5
        for i, msg in enumerate(self.messages):
            if msg["role"] == "tool" and i < len(self.messages) - keep_recent:
                content = str(msg.get("content", ""))
                if len(content) > self.TRUNCATE_OLD_TOOL_CHARS:
                    self.messages[i]["content"] = (
                        content[:self.TRUNCATE_OLD_TOOL_CHARS]
                        + f"...[{len(content)} total chars, truncated]")

    def _get_workspace_root(self) -> str:
        try:
            from config import Config
            return str(Config.WORKSPACE_ROOT)
        except ImportError:
            return os.getcwd()

    def _validate_messages(self) -> None:
        """Strip orphaned tool results (validateToolMessagesCore)."""
        valid_ids: set[str] = set()
        for m in self.messages:
            if m.get("role") == "assistant" and "tool_calls" in m:
                for tc in m["tool_calls"]:
                    valid_ids.add(tc.get("id", ""))
        self.messages = [
            m for m in self.messages
            if not (m.get("role") == "tool"
                    and m.get("tool_call_id") not in valid_ids)]

    def _build_assistant_msg(self, msg: Any) -> dict:
        assistant_msg: dict = {"role": "assistant",
                               "content": msg.content or ""}
        if msg.tool_calls:
            assistant_msg["tool_calls"] = [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name,
                              "arguments": tc.function.arguments}}
                for tc in msg.tool_calls]
        return assistant_msg

    # ── MCP Support (pre-port kept) ──────────────────────────────────

    def load_mcp_server(self, name: str, command: str, env: dict = None) -> dict:
        from mcp.client import MCPClient
        return MCPClient.connect_and_register(self, name, command, env or {})

    def _get_mcp_tool_definitions(self) -> list[dict]:
        return self._mcp_tools

    def _register_mcp_tool_handler(self, server_name: str, tool_name: str,
                                    full_name: str, process: Any) -> None:
        from tools.codex.tools import TOOL_MAP
        TOOL_MAP[full_name] = lambda **kwargs: process.call_tool(tool_name, kwargs)

    # ── Properties ──────────────────────────────────────────────────

    @property
    def tool_count(self) -> int:
        """The tools actually advertised to the model (tools service) —
        kept consistent with the system prompt's grounded count."""
        return len(self.tools_service.get_tools())

    @property
    def total_tokens_used(self) -> int:
        return self._session_tokens

    def __repr__(self) -> str:  # pragma: no cover
        return (f"CodexEngine(model={self._model_id!r}, "
                f"mode={self.mode.value}, tools={self.tool_count}, "
                f"permission={self.permission_level.value})")


# ── Factory ────────────────────────────────────────────────────────────

def create_engine(
    model: Optional[str] = None,
    mode: str = "agent",
    autopilot: bool = False,
    workspace_root: str = "",
) -> CodexEngine:
    """Create a configured CodexEngine instance."""
    mode_map = {
        "ask": AgentMode.ASK,
        "edit": AgentMode.EDIT,
        "agent": AgentMode.AGENT,
        "plan": AgentMode.PLAN,
    }
    engine = CodexEngine(
        model=model,
        mode=mode_map.get(mode, AgentMode.AGENT),
        autopilot=autopilot,
        workspace_root=workspace_root,
    )
    _ = engine.tool_registry
    return engine
