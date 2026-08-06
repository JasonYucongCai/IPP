# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/copilot/engine.py — Enhanced CodexEngine with Copilot Architecture

Integrates all Copilot patterns into Codex Local:
  - ToolCallingLoop with deferred tools, validation, autopilot
  - Composable prompt assembly
  - Hook system for extensibility
  - Context summarization & compaction
  - Enhanced sub-agent system
  - Streaming events

Compatible with the existing Codex Local API (chat(), chat_stream(), run_task())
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

logger = logging.getLogger("codex.engine")


# ── Data Types ───────────────────────────────────────────────────────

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
    """Streaming event emitted during agent execution."""
    type: str                              # tool_call | tool_result | text | done | error | compaction | start | approval
    tool: Optional[str] = None
    args: Optional[dict] = None
    content: Optional[str] = None
    rounds: Optional[int] = None
    usage: Optional[dict] = None
    timestamp: Optional[str] = None
    error: Optional[str] = None
    decision: Optional[ApprovalDecision] = None
    tool_call_id: str = ""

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
        return d


@dataclass
class TurnContext:
    """Per-turn tracking."""
    turn_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    started_at: float = field(default_factory=time.time)
    tools_called: list[str] = field(default_factory=list)
    tokens_used: int = 0
    approvals: OrderedDict = field(default_factory=OrderedDict)
    rounds_used: int = 0


# ── Enhanced Engine ──────────────────────────────────────────────────

class CodexEngine:
    """Enhanced agentic coding engine with Copilot-level architecture.

    Usage (backward-compatible with original CodexEngine):
        engine = CodexEngine(model="deepseek-v4-flash")
        engine.chat("Write a Python script to sort a CSV file")
        for event in engine.chat_stream("Explain this code"):
            print(event.type, event.tool, event.content)
    """

    # ── Configuration ─────────────────────────────────────────────

    MAX_TOOL_ROUNDS: int = 15
    COMPACT_THRESHOLD: int = 150_000             # chars
    MAX_CONTEXT: int = 1_000_000                  # DeepSeek V4 1M
    TRUNCATE_OLD_TOOL_CHARS: int = 300
    CURRENT_ROUND_MAX_RESULT_CHARS: int = 20_000  # Full result for current round
    DEFAULT_MODE: AgentMode = AgentMode.AGENT

    def __init__(
        self,
        model: Optional[str] = None,
        tools: Optional[list] = None,
        mode: AgentMode = AgentMode.AGENT,
        autopilot: bool = False,
    ):
        # LLM Provider (lazy)
        self._model_id = model
        self._llm_provider = None

        # Tool system
        self._tool_registry = None
        self._tool_filter: Optional[set[str]] = None  # Restricted tool set for sub-agents

        # Conversation state
        self.messages: list[dict] = []
        self._session_approvals: OrderedDict = OrderedDict()
        self._session_tokens: int = 0
        self._turn: Optional[TurnContext] = None
        self._rounds_used: int = 0

        # Mode
        self.mode: AgentMode = mode
        if autopilot:
            self.mode = AgentMode.AGENT

        # Sub-systems
        self.prompt_assembler = PromptAssembler()
        self.hooks = HookSystem()
        self.autopilot = AutopilotController()
        self.summarizer = ContextSummarizer()

        # MCP
        self._mcp_tools: list[dict] = []
        self._mcp_processes: dict[str, Any] = {}

        # Cached tool definitions (built once, reused across rounds)
        self._cached_tool_defs: Optional[list[dict]] = None

        # Config
        self._verbose: bool = True
        self._temperature: float = 0.3
        self._max_tokens: int = 4096

    # ── LLM Provider (lazy) ──────────────────────────────────────

    @property
    def llm(self):
        if self._llm_provider is None:
            # IPP-backed provider: every LLM call is communicated through
            # the llms.api guardrail (integrity → policy → audit)
            from LLMs.ipp_executor import IPPProvider
            self._llm_provider = IPPProvider(model=self._model_id)
        return self._llm_provider

    # ── Tool Registry (lazy — unified 45-tool registry) ──────────

    @property
    def tool_registry(self):
        if self._tool_registry is None:
            from tools.ipp_executor import get_tool_registry
            self._tool_registry = get_tool_registry()  # all tools, one registry
        return self._tool_registry

    # ── Public API (backward-compatible) ──────────────────────────

    def reset(self) -> None:
        """Clear all session state."""
        self.messages.clear()
        self._session_approvals.clear()
        self._session_tokens = 0
        self._turn = None
        self._rounds_used = 0
        self._cached_tool_defs = None
        self.autopilot.reset()
        self.summarizer.reset()
        logger.debug("Engine reset")

    def chat(self, message: str, verbose: bool = True) -> str:
        """Send a message and return the final response text (blocking).

        Backward-compatible with original CodexEngine.chat().
        """
        self._verbose = verbose
        final_text = ""
        for event in self.chat_stream(message):
            if event.type == "text":
                final_text += (event.content or "")
        return final_text

    def run_task(self, task: str, verbose: bool = True) -> str:
        """Run a complete task from scratch: reset + chat.

        Backward-compatible with original CodexEngine.run_task().
        """
        self.reset()
        return self.chat(task, verbose=verbose)

    # ── The Core Loop (streaming) ─────────────────────────────────

    def chat_stream(self, user_message: str) -> Generator[ToolCallEvent, None, None]:
        """The main agentic loop — returns a generator of ToolCallEvents.

        This is the enhanced equivalent of CodexEngine.chat_stream() with:
          - Composable prompt assembly
          - Deferred tool loading
          - Tool validation pipeline
          - Hook system
          - Autopilot continuation
          - Context summarization

        Backward-compatible with original CodexEngine.chat_stream().
        """
        yield ToolCallEvent(type="start", content="Starting agent...")

        # ── First message: build and inject system prompt ──────────
        if not self.messages:
            system_prompt = self._build_system_prompt()
            self.messages.append({"role": "system", "content": system_prompt})
            logger.debug(f"System prompt built ({len(system_prompt)} chars)")

        # ── Execute session_start hooks ────────────────────────────
        if not self._turn:
            hook_ctx = HookContext(
                event=HookSystem.SESSION_START,
                session_id=str(uuid.uuid4())[:8],
                agent_name="codex",
                mode=self.mode.value,
                messages=self.messages,
            )
            asyncio.run(self.hooks.execute(HookSystem.SESSION_START, hook_ctx))

        # ── Create turn context ────────────────────────────────────
        self._turn = TurnContext()
        self._rounds_used = 0

        # ── Truncate old tool results from previous turns ──────────
        self._truncate_old_tool_results()

        # ── Pre-compact if needed ──────────────────────────────────
        if self.summarizer.needs_compaction(self.messages):
            self.messages = self.summarizer.compact(self.messages)
            yield ToolCallEvent(type="compaction", content="Context compacted")

        # ── Execute user_prompt_submit hook ────────────────────────
        hook_ctx = HookContext(
            event=HookSystem.USER_PROMPT_SUBMIT,
            session_id="",
            mode=self.mode.value,
            messages=self.messages,
        )
        result = asyncio.run(self.hooks.execute(HookSystem.USER_PROMPT_SUBMIT, hook_ctx))
        if result.injected_text:
            user_message = result.injected_text + "\n\n" + user_message

        # ── Add user message ───────────────────────────────────────
        self.messages.append({"role": "user", "content": user_message})

        # ── THE MAIN LOOP ──────────────────────────────────────────
        for round_idx in range(1, self.MAX_TOOL_ROUNDS + 1):
            self._rounds_used = round_idx
            self._turn.rounds_used = round_idx

            # Auto-compact
            if self.summarizer.needs_compaction(self.messages):
                self.messages = self.summarizer.compact(self.messages)
                yield ToolCallEvent(type="compaction", content="Context compacted during loop")

            # Get ALL tool definitions (cached after first round) — via tools.mcp IPP node
            if self._cached_tool_defs is None:
                from ipp.api import execute as _ipp_execute
                _r = _ipp_execute("tools.mcp", {"operation": "tool_defs",
                                                "data": {"model_id": self._model_id or ""}})
                self._cached_tool_defs = _r.output.get("tool_defs", [])
            tool_defs = self._cached_tool_defs

            # Validate messages (strip orphaned tool results)
            self._validate_messages()

            # Call LLM (streaming — yields text deltas progressively)
            try:
                stream = self.llm.create_completion_stream(
                    messages=self.messages,
                    tools=tool_defs if tool_defs else None,
                    temperature=self._temperature,
                    max_tokens=self._max_tokens,
                )
                msg = None
                stream_usage = 0
                try:
                    while True:
                        kind, data = next(stream)
                        if kind == "text":
                            yield ToolCallEvent(type="text", content=data)
                        elif kind == "thinking":
                            yield ToolCallEvent(type="thinking", content=data)
                        elif kind == "usage":
                            stream_usage = data
                except StopIteration as e:
                    msg = e.value
                # Patch usage into result if API didn't provide it
                if msg is not None and msg.usage is None and stream_usage > 0:
                    msg._usage_total = stream_usage
            except Exception as e:
                logger.exception("LLM call failed")
                yield ToolCallEvent(type="error", error=f"LLM call failed: {e}")
                break

            # Track token usage
            if hasattr(msg, "usage") and msg.usage:
                used = msg.usage.total_tokens
                self._session_tokens += used
                self._turn.tokens_used += used
                yield ToolCallEvent(type="usage", usage={"tokens": used, "total": self._session_tokens})

            if msg is None:
                yield ToolCallEvent(type="error", error="LLM returned empty response")
                break

            choice = msg.choices[0]

            # ── TOOL CALLS? ────────────────────────────────────────
            if choice.message.tool_calls:
                # Record assistant message with tool_calls
                assistant_msg = choice.message.model_dump() if hasattr(choice.message, "model_dump") else {
                    "role": "assistant",
                    "content": choice.message.content,
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                        }
                        for tc in choice.message.tool_calls
                    ],
                }
                self.messages.append(assistant_msg)

                tool_calls_data = []
                for tc in choice.message.tool_calls:
                    name = tc.function.name
                    try:
                        raw_args = json.loads(tc.function.arguments)
                    except json.JSONDecodeError:
                        raw_args = {}

                    self._turn.tools_called.append(name)

                    # Execute through the registry (with validation)
                    from tools.copilot.tool_base import ToolContext as BaseToolContext
                    tool_ctx = BaseToolContext(
                        workspace_root=self._get_workspace_root(),
                        session_id=self._turn.turn_id,
                        request_id=str(uuid.uuid4())[:8],
                        agent_name="codex",
                        cancelled=False,
                    )

                    yield ToolCallEvent(type="tool_call", tool=name, args=raw_args, tool_call_id=tc.id)

                    # Execute through the tools.mcp IPP executor (guardrail + audit)
                    from ipp.api import execute as _ipp_execute
                    _r = _ipp_execute("tools.mcp", {"operation": "execute", "data": {
                        "tool_name": name, "arguments": raw_args,
                        "model_id": self._model_id or "",
                        "workspace_root": tool_ctx.workspace_root,
                        "session_id": tool_ctx.session_id,
                        "request_id": tool_ctx.request_id,
                        "agent_name": tool_ctx.agent_name,
                    }})
                    result = _r.output.get("result", "")

                    yield ToolCallEvent(type="tool_result", tool=name, content=str(result), tool_call_id=tc.id)

                    tool_calls_data.append({
                        "name": name,
                        "result": str(result),
                        "tool_call_id": tc.id,
                    })

                # Add tool results to messages (full content for current round)
                for tcd in tool_calls_data:
                    result_str = str(tcd["result"])
                    # Guard against empty results
                    if not result_str or not result_str.strip():
                        result_str = f"[Tool '{tcd['name']}' completed with no output]"
                    # Cap at a reasonable max for this round
                    if len(result_str) > self.CURRENT_ROUND_MAX_RESULT_CHARS:
                        result_str = (
                            result_str[:self.CURRENT_ROUND_MAX_RESULT_CHARS]
                            + f"\n...[truncated at {self.CURRENT_ROUND_MAX_RESULT_CHARS} chars]"
                        )
                    self.messages.append({
                        "role": "tool",
                        "tool_call_id": tcd["tool_call_id"],
                        "content": result_str,
                    })

                # If task_complete was called, stop the loop
                if any(tcd["name"] in ("task_complete", "TaskComplete") for tcd in tool_calls_data):
                    final_text = "Task completed."
                    yield ToolCallEvent(type="text", content=final_text)
                    self.messages.append({"role": "assistant", "content": final_text})
                    yield ToolCallEvent(type="done", usage={"total_tokens": self._session_tokens, "rounds": self._rounds_used})
                    return final_text

                continue  # ← Continue the loop for more tool calls

            # ── TEXT RESPONSE (no more tool calls) ─────────────────
            # Text was already streamed progressively during LLM call;
            # only append to message history, don't re-yield it.
            final_text = choice.message.content or ""
            self.messages.append({"role": "assistant", "content": final_text})

            # Execute stop hooks
            hook_ctx = HookContext(
                event=HookSystem.STOP,
                session_id="",
                mode=self.mode.value,
                messages=self.messages,
                tool_calls_this_turn=self._turn.tools_called,
                total_tool_rounds=self._rounds_used,
                tokens_used=self._session_tokens,
                final_response=final_text,
            )
            hook_result = asyncio.run(self.hooks.execute(HookSystem.STOP, hook_ctx))
            if hook_result.should_block:
                # Hook blocked — feed reason back and continue
                self.messages.append({"role": "user", "content": hook_result.block_reason})
                continue

            # Check if autopilot should continue
            if self.mode == AgentMode.AGENT:
                tool_calls_this_round = [
                    {"function": {"name": tc.function.name}}
                    for tc in (choice.message.tool_calls or [])
                ] if hasattr(choice.message, "tool_calls") else []

                if self.autopilot.is_task_complete(final_text, tool_calls_this_round):
                    yield ToolCallEvent(type="done", usage={"total_tokens": self._session_tokens})
                    return final_text

                if self.autopilot.should_continue(self.messages, final_text):
                    continuation = self.autopilot.get_continuation_message()
                    self.messages.append({"role": "user", "content": continuation})
                    continue

            yield ToolCallEvent(type="done", usage={"total_tokens": self._session_tokens, "rounds": self._rounds_used})
            return final_text

        # Exhausted rounds
        yield ToolCallEvent(
            type="error",
            error=f"Maximum tool rounds ({self.MAX_TOOL_ROUNDS}) exceeded. "
            f"Please break this task into smaller steps.",
        )

    # ── Prompt Building ──────────────────────────────────────────

    def _build_system_prompt(self) -> str:
        """Build the system prompt from composable sections."""
        ctx = PromptContext(
            mode=self.mode.value,
            workspace_root=self._get_workspace_root(),
            model_name="DeepSeek V4",
            os_name=os.name,
            autopilot_enabled=(self.mode == AgentMode.AGENT),
        )
        return self.prompt_assembler.build(ctx)

    # ── Context Management ──────────────────────────────────────

    def _truncate_old_tool_results(self) -> None:
        """Truncate tool results from previous turns to save context."""
        keep_recent = 5
        for i, msg in enumerate(self.messages):
            if msg["role"] == "tool" and i < len(self.messages) - keep_recent:
                content = str(msg.get("content", ""))
                if len(content) > self.TRUNCATE_OLD_TOOL_CHARS:
                    self.messages[i]["content"] = (
                        content[:self.TRUNCATE_OLD_TOOL_CHARS]
                        + f"...[{len(content)} total chars, truncated]"
                    )

    def _get_workspace_root(self) -> str:
        """Get the workspace root directory."""
        try:
            from config import Config
            return str(Config.WORKSPACE_ROOT)
        except ImportError:
            return os.getcwd()

    # ── Message Validation ───────────────────────────────────────

    def _validate_messages(self) -> None:
        """Strip orphaned tool results (no matching assistant tool_call).

        Copilot equivalent: validateToolMessagesCore()
        """
        # Get all tool_call IDs from assistant messages
        valid_ids: set[str] = set()
        for m in self.messages:
            if m.get("role") == "assistant" and "tool_calls" in m:
                for tc in m["tool_calls"]:
                    valid_ids.add(tc.get("id", ""))

        # Remove orphaned tool messages
        self.messages = [
            m for m in self.messages
            if not (m.get("role") == "tool" and m.get("tool_call_id") not in valid_ids)
        ]

    # ── MCP Support ──────────────────────────────────────────────

    def load_mcp_server(self, name: str, command: str, env: dict = None) -> dict:
        """Load and register an MCP server's tools."""
        from mcp.client import MCPClient
        return MCPClient.connect_and_register(self, name, command, env or {})

    def _get_mcp_tool_definitions(self) -> list[dict]:
        """Get OpenAI-format definitions for MCP tools."""
        return self._mcp_tools

    def _register_mcp_tool_handler(self, server_name: str, tool_name: str,
                                    full_name: str, process: Any) -> None:
        """Register an MCP tool in the global TOOL_MAP."""
        from tools.codex.tools import TOOL_MAP
        TOOL_MAP[full_name] = lambda **kwargs: process.call_tool(tool_name, kwargs)

    # ── Properties ────────────────────────────────────────────────

    @property
    def tool_count(self) -> int:
        return self.tool_registry.tool_count + len(self._mcp_tools)

    @property
    def total_tokens_used(self) -> int:
        return self._session_tokens


# ── Factory ──────────────────────────────────────────────────────────

def create_engine(
    model: Optional[str] = None,
    mode: str = "agent",
    autopilot: bool = False,
) -> CodexEngine:
    """Create a configured CodexEngine instance.

    Tools are eagerly registered so tool_count is accurate immediately.
    """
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
    )
    # Eagerly register tools so tool_count is accurate
    _ = engine.tool_registry
    return engine
