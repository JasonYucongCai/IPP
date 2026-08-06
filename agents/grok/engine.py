# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/engine.py — GrokEngine: Pure Grok Agentic Loop

Ported from Rust: xai-grok-shell + xai-grok-agent

PURE Grok architecture — no Copilot dependencies:
  - LLM: DeepSeekProvider (or any via LLMs/)
  - ToolBridge: wraps ToolRegistry + MCP, filters by toolset preset
  - GrokPromptBuilder: composable prompt sections
  - PermissionChecker: mode-based tool gating (5 modes)
  - GoalManager: token budgets, verification stages, continuations
  - SystemReminderManager: TodoGate/TodoNudge task discipline
  - CompactionEngine: two-pass context compaction with quality gates
  - LazinessDetector: doom-loop detection with recovery nudges

Usage:
    from agents.grok import GrokEngine
    engine = GrokEngine()
    engine.chat("Build a REST API")
    engine = GrokEngine.from_preset("orchestrator")
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Generator, Optional

from config import Config
from .definition import (
    AgentDefinition, PermissionMode, PromptAudience,
    get_toolset, get_builtin_agent,
)
from .goal import GoalManager, Goal, GoalStatus
from .reminders import ReminderPolicy, SystemReminderManager, TodoNudgeConfig, TodoGateConfig
from .compaction import CompactionPolicy, CompactionEngine
from .permission import PermissionChecker, PermissionDecision
from .laziness import LazinessDetector, LazinessConfig
from .prompts import build_grok_prompt
from .tool_bridge import ToolBridge, create_tool_bridge

logger = logging.getLogger("codex.grok.engine")


# ══════════════════════════════════════════════════════════════════════════════
# Data Types
# ══════════════════════════════════════════════════════════════════════════════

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
    type: str  # start | tool_call | tool_result | text | done | error | compaction | approval | reminder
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
        if self.tool: d["tool"] = self.tool
        if self.args: d["args"] = self.args
        if self.content: d["content"] = self.content
        if self.rounds is not None: d["rounds"] = self.rounds
        if self.usage: d["usage"] = self.usage
        if self.error: d["error"] = self.error
        return d


@dataclass
class TurnContext:
    turn_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    started_at: float = field(default_factory=time.time)
    tools_called: list[str] = field(default_factory=list)
    tokens_used: int = 0
    approvals: OrderedDict = field(default_factory=OrderedDict)
    rounds_used: int = 0
    edits_made: int = 0


# ══════════════════════════════════════════════════════════════════════════════
# GrokEngine — Pure Grok, no Copilot dependencies
# ══════════════════════════════════════════════════════════════════════════════

class GrokEngine:
    """Production-grade Grok agentic coding engine.

    All subsystems are Grok-native — no Copilot hooks or autopilot.
    Grok's own patterns handle the full lifecycle:
      - Reminders enforce task discipline (TodoGate/TodoNudge)
      - LazinessDetector recovers from stuck loops
      - CompactionEngine manages context window
      - GoalManager tracks multi-session progress
      - PermissionChecker gates tool execution by mode
    """

    MAX_TOOL_ROUNDS: int = 30
    MAX_CONTEXT: int = 1_000_000
    TRUNCATE_OLD_TOOL_CHARS: int = 300
    CURRENT_ROUND_MAX_RESULT_CHARS: int = 20_000  # Full result for current round

    def __init__(
        self,
        definition: Optional[AgentDefinition] = None,
        model: Optional[str] = None,
        mode: AgentMode = AgentMode.AGENT,
        autopilot: bool = False,
        workspace_root: str = "",
    ):
        # ── Agent definition ──────────────────────────────────────────
        self.definition = (definition or get_builtin_agent("grok")
                          or AgentDefinition())
        self.mode = mode
        self._autopilot_enabled = autopilot
        self._workspace_root = workspace_root or str(Config.WORKSPACE_ROOT)

        # ── LLM (lazy) ───────────────────────────────────────────────
        self._model_id = model
        self._llm_provider = None

        # ── Tool Bridge (lazy) ───────────────────────────────────────
        self._tool_bridge: Optional[ToolBridge] = None
        self._mcp_tools: list[dict] = []
        self._mcp_processes: dict[str, Any] = {}

        # ── Conversation state ───────────────────────────────────────
        self.messages: list[dict] = []
        self._session_approvals: OrderedDict = OrderedDict()
        self._session_tokens: int = 0
        self._turn: Optional[TurnContext] = None
        self._rounds_used: int = 0

        # ── Grok subsystems (all native, no Copilot imports) ─────────
        self.goal_manager = GoalManager()
        self.reminders = SystemReminderManager(
            policy=ReminderPolicy(
                enabled=autopilot,
                todo_nudge=TodoNudgeConfig(enabled=autopilot),
                todo_gate=TodoGateConfig(enabled=autopilot),
            ))
        self.compaction_engine = CompactionEngine(
            policy=CompactionPolicy.default_grok())
        self.permission_checker = PermissionChecker(
            mode=self.definition.permission_mode)
        self.laziness_detector = LazinessDetector(
            LazinessConfig(enabled=True))

        # ── Optional Grok subsystems (lazy init) ─────────────────────
        self._hook_dispatcher = None
        self._command_registry = None
        self._memory_dream = None

        # ── Cached tool definitions (built once, reused across rounds)
        self._cached_tool_defs: Optional[list[dict]] = None

        # ── Config ───────────────────────────────────────────────────
        self._verbose = True
        self._temperature = Config.TEMPERATURE
        self._max_tokens = Config.MAX_TOKENS

    # ══════════════════════════════════════════════════════════════════
    # Factory Methods
    # ══════════════════════════════════════════════════════════════════

    @classmethod
    def from_preset(cls, preset_name: str, **kwargs) -> "GrokEngine":
        d = get_builtin_agent(preset_name)
        if not d:
            # Check if it's a toolset preset name
            from .definition import TOOLSET_PRESETS
            if preset_name in TOOLSET_PRESETS:
                d = AgentDefinition(
                    name=preset_name,
                    description=f"Grok — {preset_name} preset",
                    toolset_preset=preset_name,
                )
            else:
                logger.debug(f"Unknown preset '{preset_name}', using 'grok'")
                d = get_builtin_agent("grok")
        return cls(definition=d, **kwargs)

    @classmethod
    def from_definition(cls, definition: AgentDefinition, **kwargs) -> "GrokEngine":
        return cls(definition=definition, **kwargs)

    @classmethod
    def from_discovery(cls, agent_name: str, workspace_root: str = "",
                       **kwargs) -> "GrokEngine":
        from .discovery import AgentDiscovery
        discovery = AgentDiscovery(workspace_root)
        d = discovery.find(agent_name)
        if not d:
            names = discovery.list_names()
            raise ValueError(f"Agent '{agent_name}' not found. Available: {names}")
        return cls(definition=d, workspace_root=workspace_root, **kwargs)

    # ── Lazy properties ──────────────────────────────────────────────

    @property
    def llm(self):
        if self._llm_provider is None:
            # IPP-backed provider: every LLM call is communicated through
            # the llms.api guardrail (integrity → policy → audit)
            from LLMs.ipp_executor import IPPProvider
            model = self._model_id or self.definition.model_override_name or None
            self._llm_provider = IPPProvider(model=model)
            self.compaction_engine.set_llm(self._llm_provider)
        return self._llm_provider

    @property
    def tool_bridge(self) -> ToolBridge:
        if self._tool_bridge is None:
            # Always use the toolset preset — never expose all tools
            allowed = set(self.definition.tools
                         or get_toolset(self.definition.toolset_preset))
            disallowed = set(self.definition.disallowed_tools)
            self._tool_bridge = create_tool_bridge(
                allowed_tools=allowed,
                disallowed_tools=disallowed if disallowed else None)
        return self._tool_bridge

    @property
    def hook_dispatcher(self):
        if self._hook_dispatcher is None:
            from .hooks import HookDispatcher
            self._hook_dispatcher = HookDispatcher(self._workspace_root)
            self._hook_dispatcher.load()
        return self._hook_dispatcher

    @property
    def command_registry(self):
        if self._command_registry is None:
            from .commands import create_default_registry
            self._command_registry = create_default_registry()
        return self._command_registry

    @property
    def memory_dream(self):
        if self._memory_dream is None:
            from .memory_dream import MemoryDream, DreamConfig
            self._memory_dream = MemoryDream(
                llm_provider=self._llm_provider,
                config=DreamConfig(enabled=True))
        return self._memory_dream

    # ══════════════════════════════════════════════════════════════════
    # Public API
    # ══════════════════════════════════════════════════════════════════

    @property
    def tool_count(self) -> int:
        return self.tool_bridge.get_tool_count()

    @property
    def total_tokens_used(self) -> int:
        return self._session_tokens

    def reset(self) -> None:
        self.messages.clear()
        self._session_approvals.clear()
        self._session_tokens = 0
        self._turn = None
        self._rounds_used = 0
        self._cached_tool_defs = None
        self.goal_manager.reset()
        self.reminders.reset()
        self.compaction_engine.reset()
        self.permission_checker.reset()
        self.laziness_detector.reset()
        self._tool_bridge = None
        self._hook_dispatcher = None
        self._command_registry = None
        self._memory_dream = None
        logger.debug("GrokEngine: full reset")

    def chat(self, message: str, verbose: bool = True) -> str:
        self._verbose = verbose
        final_text = ""
        for event in self.chat_stream(message):
            if event.type == "text":
                final_text += (event.content or "")
        return final_text

    def run_task(self, task: str, verbose: bool = True) -> str:
        self.reset()
        return self.chat(task, verbose=verbose)

    # ══════════════════════════════════════════════════════════════════
    # Core Agentic Loop — PURE GROK PIPELINE
    # ══════════════════════════════════════════════════════════════════

    def chat_stream(self, user_message: str) -> Generator[ToolCallEvent, None, None]:
        """THE GROK AGENTIC LOOP.

        Pure Grok pipeline (no Copilot dependencies):
          1. Build composable Grok system prompt
          2. Inject goal continuation context
          3. Pre-compact context if needed
          4. LLM call → Permission check → ToolBridge dispatch
          5. Laziness detection → recovery nudge injection
          6. Todo nudge/gate → enforce task discipline
          7. Auto-compact between rounds
          8. Max-round exhaust → graceful stop
        """
        yield ToolCallEvent(type="start", content="Starting Grok agent...")

        # ── Build Grok system prompt ─────────────────────────────────
        if not self.messages:
            active_goal_titles = [g.title for g in self.goal_manager.list_active()]
            prompt = build_grok_prompt(
                definition=self.definition,
                audience=PromptAudience.PRIMARY,
                mode=self.mode.value,
                workspace_root=self._workspace_root,
                active_goals=active_goal_titles,
            )
            self.messages.append({"role": "system", "content": prompt})
            logger.debug(f"Grok prompt: {len(prompt)} chars, "
                        f"toolset={self.definition.toolset_preset}")

        # ── Goal continuation context ────────────────────────────────
        goal_ctx = self.goal_manager.get_continuation_context()
        if goal_ctx and len(self.messages) <= 1:
            self.messages.append({"role": "system", "content": goal_ctx})

        # ── Turn init ────────────────────────────────────────────────
        self._turn = TurnContext()
        self._rounds_used = 0
        self.reminders.start_turn()
        self.laziness_detector.on_turn_start()

        # ── Truncate old tool results from previous turns ─────────────
        self._truncate_old_tool_results()

        # ── Pre-compact ──────────────────────────────────────────────
        if self.compaction_engine.needs_compaction(self.messages):
            self.messages = self.compaction_engine.compact(self.messages)
            yield ToolCallEvent(type="compaction", content="Context compacted")

        # ── Add user message ─────────────────────────────────────────
        # Check for slash commands
        cmd_result = self.command_registry.execute(user_message, {
            "engine": self, "registry": self.command_registry,
            "workspace_root": self._workspace_root,
        })
        if cmd_result is not None:
            self.messages.append({"role": "user", "content": user_message})
            self.messages.append({"role": "assistant", "content": cmd_result})
            yield ToolCallEvent(type="text", content=cmd_result)
            yield ToolCallEvent(type="done")
            return cmd_result

        self.messages.append({"role": "user", "content": user_message})

        # ══════════════════════════════════════════════════════════════
        # MAIN TOOL-CALLING LOOP
        # ══════════════════════════════════════════════════════════════
        for round_idx in range(1, self.MAX_TOOL_ROUNDS + 1):
            self._rounds_used = round_idx
            self._turn.rounds_used = round_idx

            # ── Mid-loop compaction ──────────────────────────────────
            if self.compaction_engine.needs_compaction(self.messages):
                if self.memory_dream.config.enabled:
                    self.memory_dream.simple_dream(self.messages)
                self.messages = self.compaction_engine.compact(self.messages)
                yield ToolCallEvent(type="compaction")

            # ── Tool definitions (filtered by agent's toolset preset, cached) ─
            if self._cached_tool_defs is None:
                self._cached_tool_defs = self.tool_bridge.get_tool_definitions(
                    self._model_id or "")
            tool_defs = self._cached_tool_defs

            # ── Call LLM (streaming — yields text deltas progressively) ─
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
                if msg is not None and msg.usage is None and stream_usage > 0:
                    msg._usage_total = stream_usage
            except Exception as e:
                logger.exception("LLM call failed")
                yield ToolCallEvent(type="error", error=str(e))
                break

            # ── Token tracking ───────────────────────────────────────
            if hasattr(msg, "usage") and msg.usage:
                used = msg.usage.total_tokens
                self._session_tokens += used
                self._turn.tokens_used += used
                if self.goal_manager.active_goal:
                    self.goal_manager.add_tokens(
                        self.goal_manager.active_goal.goal_id, used)
                yield ToolCallEvent(type="usage", usage={
                    "tokens": used, "total": self._session_tokens})

            choice = msg.choices[0] if msg is not None else None
            if choice is None:
                yield ToolCallEvent(type="error", error="LLM returned empty response")
                break
            response_text = choice.message.content or ""

            # ══════════════════════════════════════════════════════════
            # TOOL CALLS — permission-gated, bridge-dispatched
            # ══════════════════════════════════════════════════════════
            if choice.message.tool_calls:
                self.messages.append(self._build_assistant_msg(choice.message))

                tool_results: list[tuple[str, str, str]] = []
                for tc in choice.message.tool_calls:
                    name = tc.function.name
                    try:
                        raw_args = json.loads(tc.function.arguments)
                    except json.JSONDecodeError:
                        raw_args = {}

                    self._turn.tools_called.append(name)

                    # ── Grok Permission Check ────────────────────────
                    perm = self.permission_checker.check(name, raw_args)
                    if perm.decision == PermissionDecision.DENY:
                        yield ToolCallEvent(type="approval", tool=name,
                                           decision=ApprovalDecision.DENIED)
                        tool_results.append((name, f"Denied: {perm.reason}", tc.id))
                        continue

                    # ── Grok Hook PreToolUse check (blocking) ───────
                    from .hooks import HookDecision, HookEvent
                    hook_decision = self.hook_dispatcher.dispatch_pre_tool(
                        name, raw_args)
                    if hook_decision == HookDecision.DENY:
                        yield ToolCallEvent(type="approval", tool=name,
                                           decision=ApprovalDecision.DENIED)
                        tool_results.append((name, "Denied by hook", tc.id))
                        continue

                    # ── Execute via Grok ToolBridge ──────────────────
                    yield ToolCallEvent(type="tool_call", tool=name,
                                       args=raw_args, tool_call_id=tc.id)

                    from tools.copilot.tool_base import ToolContext as TcCtx
                    tctx = TcCtx(
                        workspace_root=self._workspace_root,
                        session_id=self._turn.turn_id,
                        request_id=str(uuid.uuid4())[:8],
                        agent_name="grok", cancelled=False,
                    )
                    result_str = asyncio.run(
                        self.tool_bridge.call(name, raw_args, tctx,
                                             self._model_id or ""))

                    yield ToolCallEvent(type="tool_result", tool=name,
                                       content=result_str, tool_call_id=tc.id)

                    self.reminders.on_tool_call(name)
                    tool_results.append((name, result_str, tc.id))

                    # Track edits for laziness
                    if name in ("write_file", "create_file", "replace_string",
                               "apply_patch", "multi_replace_string",
                               "create_directory"):
                        self._turn.edits_made += 1

                # ── Append tool results (full content for current round) ─
                for tname, result_str, tc_id in tool_results:
                    # Guard against empty results
                    if not result_str or not result_str.strip():
                        result_str = f"[Tool '{tname}' completed with no output]"
                    # Cap at a reasonable max for this round
                    if len(result_str) > self.CURRENT_ROUND_MAX_RESULT_CHARS:
                        result_str = (
                            result_str[:self.CURRENT_ROUND_MAX_RESULT_CHARS]
                            + f"\n...[truncated at {self.CURRENT_ROUND_MAX_RESULT_CHARS} chars]"
                        )
                    self.messages.append({
                        "role": "tool", "tool_call_id": tc_id,
                        "content": result_str,
                    })

                # ── Grok Laziness Detection ──────────────────────────
                self.laziness_detector.on_response(
                    response_text,
                    [n for n, _, _ in tool_results])
                if self.laziness_detector.is_stuck():
                    nudge = self.laziness_detector.get_recovery_nudge()
                    if nudge:
                        self.messages.append(
                            self.reminders.wrap_as_system_message(nudge))
                        yield ToolCallEvent(type="reminder", content=nudge)

                # ── Fatal laziness (stuck web loop) → force stop ──
                if self.laziness_detector.is_fatal():
                    stuck_msg = (
                        "You are stuck in a web retry loop with no progress. "
                        "Summarize what you know and call task_complete NOW. "
                        "Do NOT make any more web_search or web_fetch calls."
                    )
                    self.messages.append(
                        self.reminders.wrap_as_system_message(stuck_msg))
                    yield ToolCallEvent(type="reminder", content=stuck_msg)

                # ── Grok Todo Nudge ──────────────────────────────────
                nudge = self.reminders.evaluate_todo_nudge()
                if nudge:
                    self.messages.append(
                        self.reminders.wrap_as_system_message(nudge))
                    yield ToolCallEvent(type="reminder", content=nudge)

                # ── task_complete check ──────────────────────────────
                if any(n in ("task_complete", "TaskComplete")
                       for n, _, _ in tool_results):
                    yield ToolCallEvent(type="text", content="Task completed.")
                    self.messages.append(
                        {"role": "assistant", "content": "Task completed."})
                    yield ToolCallEvent(type="done", usage={
                        "total_tokens": self._session_tokens,
                        "rounds": self._rounds_used})
                    return "Task completed."

                if self.goal_manager.active_goal:
                    self.goal_manager.add_round(
                        self.goal_manager.active_goal.goal_id)
                continue

            # ══════════════════════════════════════════════════════════
            # TEXT RESPONSE — check gates, interjections, then yield
            # Text was already streamed progressively; avoid duplicate yield.
            # ══════════════════════════════════════════════════════════
            self.messages.append({"role": "assistant", "content": response_text})

            self.laziness_detector.on_response(response_text, [])

            # ── Parse interjections ────────────────────────────────
            from .commands import parse_interjections
            interjections = parse_interjections(response_text)
            for inj in interjections:
                if inj.type == "task_complete":
                    yield ToolCallEvent(type="done", usage={
                        "total_tokens": self._session_tokens,
                        "rounds": self._rounds_used})
                    return response_text

            # ── Grok Todo Gate ───────────────────────────────────────
            if self.mode in (AgentMode.AGENT, AgentMode.EDIT):
                gate = self.reminders.evaluate_todo_gate(
                    self._turn.tools_called)
                if gate:
                    self.messages.append(
                        self.reminders.wrap_as_system_message(gate))
                    yield ToolCallEvent(type="reminder", content=gate)
                    continue

            yield ToolCallEvent(type="done", usage={
                "total_tokens": self._session_tokens,
                "rounds": self._rounds_used})
            return response_text

        # ── Max rounds exhausted ─────────────────────────────────────
        stats = (f"{self._rounds_used} rounds, {self._session_tokens:,} tokens used. "
                 f"Laziness level: {self.laziness_detector.current_level.value}.")
        final = (f"Maximum tool rounds ({self.MAX_TOOL_ROUNDS}) exhausted. "
                 f"{stats} Task may be incomplete — try a more focused prompt "
                 f"or break the task into smaller steps.")
        yield ToolCallEvent(type="text", content=final)
        yield ToolCallEvent(type="done", usage={
            "total_tokens": self._session_tokens,
            "rounds": self._rounds_used})
        return final

    # ══════════════════════════════════════════════════════════════════
    # Helpers
    # ══════════════════════════════════════════════════════════════════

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

    def _build_assistant_msg(self, msg) -> dict:
        if hasattr(msg, "model_dump"):
            return msg.model_dump()
        return {
            "role": "assistant", "content": msg.content,
            "tool_calls": [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name,
                              "arguments": tc.function.arguments}}
                for tc in (msg.tool_calls or [])
            ],
        }

    # ══════════════════════════════════════════════════════════════════
    # Goal Management
    # ══════════════════════════════════════════════════════════════════

    def create_goal(self, title: str, description: str = "",
                    token_budget: int = 0, max_rounds: int = 0,
                    completion_criteria: list[str] = None) -> Goal:
        return self.goal_manager.create_goal(
            title=title, description=description,
            token_budget=token_budget, max_tool_rounds=max_rounds,
            completion_criteria=completion_criteria)

    def get_goals_summary(self) -> dict:
        return self.goal_manager.get_summary()

    # ══════════════════════════════════════════════════════════════════
    # MCP
    # ══════════════════════════════════════════════════════════════════

    def load_mcp_server(self, name: str, command: str) -> bool:
        try:
            from mcp import MCPClient
            return bool(MCPClient.connect_and_register(
                self, name=name, command=command))
        except Exception as e:
            logger.error(f"MCP load failed: {e}")
            return False

    def disconnect_mcp(self, name: str) -> bool:
        try:
            from mcp import MCPClient
            return MCPClient.disconnect(self, name=name)
        except Exception as e:
            logger.error(f"MCP disconnect: {e}")
            return False

    # ══════════════════════════════════════════════════════════════════
    # Diagnostics
    # ══════════════════════════════════════════════════════════════════

    def get_diagnostics(self) -> dict:
        return {
            "engine": "grok",
            "definition": self.definition.to_dict(),
            "mode": self.mode.value,
            "autopilot": self._autopilot_enabled,
            "session_tokens": self._session_tokens,
            "tools": self.tool_count,
            "tool_bridge": self.tool_bridge.get_stats(),
            "goals": self.goal_manager.get_summary(),
            "compaction": self.compaction_engine.get_stats(),
            "laziness": self.laziness_detector.get_summary(),
            "permissions": self.permission_checker.get_summary(),
            "reminders_enabled": self.reminders.policy.enabled,
            "hooks": self.hook_dispatcher.get_stats(),
            "dream": self.memory_dream.get_stats(),
            "slash_commands": len(self.command_registry.list_visible()),
        }


# ══════════════════════════════════════════════════════════════════════════════
# Factory for EngineRegistry
# ══════════════════════════════════════════════════════════════════════════════

def create_engine(mode: str = "agent", autopilot: bool = False,
                  preset: str = "grok", **kwargs) -> GrokEngine:
    mode_map = {"ask": AgentMode.ASK, "edit": AgentMode.EDIT,
                "agent": AgentMode.AGENT, "plan": AgentMode.PLAN}
    return GrokEngine.from_preset(
        preset_name=preset, mode=mode_map.get(mode, AgentMode.AGENT),
        autopilot=autopilot, **kwargs)
