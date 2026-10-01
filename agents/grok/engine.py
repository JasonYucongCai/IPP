# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/engine.py — GrokEngine: the Grok agentic engine (grok-build port)

The engine now realizes the full grok-build architecture (mapped from
grok-build-main 2026-08-28):

  xai-grok-shell/src/session/turn.rs     →  the turn loop below: prompt
      gate hooks, sampling with bounded transient retries + doom-loop
      detection, tool batches (same-file serialized, otherwise
      concurrent), interjection drain, turn-end gates
  xai-chat-state                          →  ChatState wrapping messages
      (prompt_index, snapshot/restore, repair_history, prune)
  xai-interjection-core                   →  InterjectionBuffer (steer())
  xai-agent-lifecycle InputPolicy         →  InputPolicy classification
  xai-grok-session-events                 →  SessionEventTracker
  xai-grok-compaction code_compaction     →  full-replace compaction at
      85% token threshold + segment archive + memory flush
  xai-grok-memory                         →  WorkspaceMemory MEMORY.md
  xai-hunk-tracker                        →  HunkTracker edit records
  xai-grok-sampler                        →  SamplingEvent + retry state
  xai-tool-runtime                        →  output caps, ToolError,
      same-file locks, ToolRunResult
  xai-circuit-breaker                     →  provider breaker

The pre-port surface (chat, chat_stream, run_task, reset, presets,
discovery, goals, diagnostics) is unchanged.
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

from config import Config
from .definition import (
    AgentDefinition, PermissionMode, PromptAudience,
    get_toolset, get_builtin_agent,
)
from .permission import PermissionChecker, PermissionDecision
from .prompts import build_grok_prompt
from .compaction import CompactionPolicy, CompactionEngine
from .tool_bridge import ToolBridge, create_tool_bridge
from .hooks import HookDispatcher, HookDecision, HookEvent
from .commands import create_default_registry
from .goal import GoalManager, Goal
from .reminders import (ReminderPolicy, SystemReminderManager,
                        TodoNudgeConfig, TodoGateConfig)
from .laziness import LazinessDetector, LazinessConfig
from .memory_dream import MemoryDream, DreamConfig

# ── grok-build architecture modules (new) ────────────────────────────
from agents.grok.chat_state import ChatState, ChatStateSnapshot
from agents.grok.circuit_breaker import (CircuitBreaker, Outcome,
                                         get_breaker_registry)
from agents.grok.compaction_full import (CompactionDetail, SegmentArchive,
                                         append_reminder_block,
                                         apply_full_replace_compaction,
                                         select_turns_to_compact)
from agents.grok.hunk_tracker import HunkTracker
from agents.grok.input_policy import (InputPolicy, SyntheticReason,
                                      SyntheticUserMessage)
from agents.grok.interjections import InterjectionBuffer
from agents.grok.memory_files import WorkspaceMemory
from agents.grok.sampling import (DoomLoopDetector, SamplingEvent,
                                  SamplingEventKind, TransientRetryState)
from agents.grok.session_events import EventTracker, TurnPhase
from agents.grok.session_persistence import ActiveSessions, SessionStore
from agents.grok.token_estimation import (estimate_history_tokens,
                                          exceeds_threshold,
                                          usage_percentage)
from agents.grok.tool_runtime import (DEFAULT_TOOL_OUTPUT_CHARS,
                                      ToolRunResult, cap_tool_output,
                                      run_tool_calls)

logger = logging.getLogger("codex.grok.engine")

AUTO_COMPACT_THRESHOLD_PERCENT = 85.0
OUTPUT_TOKEN_LIMIT_RECOVERIES = 5


class _TurnInterrupted(Exception):
    """Raised when a mid-stream abort interrupts sampling."""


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
    """Streaming event emitted during agent execution."""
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
    data: Optional[dict] = None            # hunk/tool-specific data
    phase: Optional[str] = None            # TurnPhase label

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


# ══════════════════════════════════════════════════════════════════════════════
# GrokEngine
# ══════════════════════════════════════════════════════════════════════════════

class GrokEngine:
    """Production-grade Grok agentic coding engine (grok-build port).

    All subsystems are Grok-native — goals, reminders, laziness,
    compaction, permissions, plus the ported architecture: chat state,
    interjections, session events, retry/doom-loop sampling, full-
    replace compaction, memory files, hunk tracking, persistence.
    """

    MAX_TOOL_ROUNDS: int = 30
    MAX_CONTEXT: int = 1_000_000
    TRUNCATE_OLD_TOOL_CHARS: int = 300
    CURRENT_ROUND_MAX_RESULT_CHARS: int = DEFAULT_TOOL_OUTPUT_CHARS

    # Tools that edit the workspace (hunk-tracked)
    EDIT_TOOLS = ("write_file", "create_file", "replace_string",
                  "apply_patch", "multi_replace_string", "create_directory")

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

        # ── Grok subsystems (all native) ─────────────────────────────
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

        # ── grok-build architecture subsystems (new) ─────────────────
        self.chat_state = ChatState(backing_list=self.messages)
        self.interjections = InterjectionBuffer()
        self.events = EventTracker()
        self.retry_state = TransientRetryState()
        self.doom_loop = DoomLoopDetector()
        self.hunk_tracker = HunkTracker()
        self.memory_files = WorkspaceMemory(self._workspace_root)
        self.session_store = SessionStore()
        self.active_sessions = ActiveSessions()
        self.segment_archive = SegmentArchive(
            os.path.join(self._workspace_root, ".grok"))
        self.breaker: CircuitBreaker = get_breaker_registry().get(
            "grok.provider", threshold=0.5, min_samples=10)
        self._compact_detail = CompactionDetail.Balanced

        # ── Control surface ──────────────────────────────────────────
        self._abort_requested = False
        self._turn_active = False
        self._todo_gate_fires = 0
        self._output_limit_recoveries = 0

        # ── Cached tool definitions ──────────────────────────────────
        self._cached_tool_defs: Optional[list[dict]] = None

        # ── Config ───────────────────────────────────────────────────
        self._verbose = True
        self._temperature = Config.TEMPERATURE
        self._max_tokens = Config.MAX_TOKENS

        # Register this session as active
        try:
            self.active_sessions.register(self.session_store.session_id,
                                          self._workspace_root)
        except Exception:
            pass

    # ══════════════════════════════════════════════════════════════════
    # Factory Methods (pre-port kept)
    # ══════════════════════════════════════════════════════════════════

    @classmethod
    def from_preset(cls, preset_name: str, **kwargs) -> "GrokEngine":
        d = get_builtin_agent(preset_name)
        if not d:
            from .definition import TOOLSET_PRESETS
            if preset_name in TOOLSET_PRESETS:
                d = AgentDefinition(name=preset_name,
                                    description=f"Grok — {preset_name} preset",
                                    toolset_preset=preset_name)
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

    # ── Lazy properties (pre-port kept) ──────────────────────────────

    @property
    def llm(self):
        if self._llm_provider is None:
            from LLMs.ipp_executor import IPPProvider
            model = self._model_id or self.definition.model_override_name or None
            self._llm_provider = IPPProvider(model=model)
            self.compaction_engine.set_llm(self._llm_provider)
        return self._llm_provider

    @property
    def tool_bridge(self) -> ToolBridge:
        if self._tool_bridge is None:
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
    # Public API (pre-port kept)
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
        self.hunk_tracker.reset()
        self.doom_loop.reset()
        self.retry_state.reset_prompt()
        self.interjections = InterjectionBuffer()
        self._tool_bridge = None
        self._hook_dispatcher = None
        self._command_registry = None
        self._memory_dream = None
        self._abort_requested = False
        self._todo_gate_fires = 0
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
    # Control surface (interjections + abort)
    # ══════════════════════════════════════════════════════════════════

    def steer(self, content: str) -> None:
        """Mid-turn steering (InterjectionBuffer port).

        The message is framed as a <user_query> interjection and
        drained between tool batches — the turn is NOT cancelled.
        """
        self.interjections.push(content)
        self.events.interjected()

    def abort(self) -> None:
        """Fatal cancel (Esc/Ctrl+C port) — the turn aborts at the
        next safe point."""
        self._abort_requested = True

    # ══════════════════════════════════════════════════════════════════
    # Core Agentic Loop — the grok-build turn flow
    # ══════════════════════════════════════════════════════════════════

    def chat_stream(self, user_message: str) -> Generator[ToolCallEvent, None, None]:
        """THE GROK TURN LOOP (xai-grok-shell session/turn.rs port).

        1. Prompt gate (UserPromptSubmit hooks — may block the turn)
        2. Turn started (lifecycle + session event) + prompt_index
        3. System prompt + memory context injection
        4. Loop: interjection drain → sampling (bounded transient
           retries, doom-loop detection, circuit breaker) →
           tool batch (permission → PreToolUse hook gate → same-file
           serialized / concurrent execution → hunk tracking) →
           laziness + todo nudge
        5. Turn end: Stop gate hooks (block-and-continue), todo gate,
           completion requirement, summary + persistence
        """
        self._abort_requested = False
        yield ToolCallEvent(type="start", content="Starting Grok agent...")

        # ── Prompt gate — UserPromptSubmit hooks may block (exit 2) ──
        prompt_gate = self.hook_dispatcher.dispatch_prompt(
            user_message, extra={"session_id": self.session_store.session_id})
        if prompt_gate.decision == HookDecision.DENY:
            reason = prompt_gate.block_reason or "blocked by hook"
            yield ToolCallEvent(type="error",
                                error=f"Prompt blocked by hook: {reason}")
            return ""
        if prompt_gate.injected_context:
            user_message = (prompt_gate.injected_context + "\n\n"
                            + user_message)

        # ── Turn started (session event + lifecycle) ─────────────────
        self.events.turn_started(model_id=self._model_id or "")
        self.events.phase_changed(TurnPhase.WaitingForModel)
        self.hook_dispatcher.dispatch(HookEvent.SESSION_START)

        # ── System prompt + memory context ───────────────────────────
        if not self.messages:
            active_goal_titles = [g.title
                                  for g in self.goal_manager.list_active()]
            prompt = build_grok_prompt(
                definition=self.definition,
                audience=PromptAudience.PRIMARY,
                mode=self.mode.value,
                workspace_root=self._workspace_root,
                active_goals=active_goal_titles,
            )
            # Ground the tool count — models hallucinate this otherwise.
            prompt = (prompt.rstrip()
                      + f"\n\nYou have access to exactly "
                        f"{len(self.tool_bridge.get_tool_definitions(self._model_id or ''))} "
                        f"tools. For simple conversational questions, "
                        f"answer directly without calling tools.")
            memory_ctx = self.memory_files.memory_context()
            if memory_ctx:
                prompt = prompt.rstrip() + "\n\n" + memory_ctx
                yield ToolCallEvent(type="memory",
                                    content="Loaded workspace memory")
            self.messages.append({"role": "system", "content": prompt})

        # ── Goal continuation context ────────────────────────────────
        goal_ctx = self.goal_manager.get_continuation_context()
        if goal_ctx and len(self.messages) <= 1:
            self.messages.append({"role": "system", "content": goal_ctx})

        # ── Turn init ────────────────────────────────────────────────
        self._turn = TurnContext()
        self._rounds_used = 0
        self.reminders.start_turn()
        self.laziness_detector.on_turn_start()
        self.retry_state.reset_prompt()
        self.doom_loop.reset()
        self._todo_gate_fires = 0
        self._turn_active = True
        self.chat_state.begin_turn_capture()

        # ── Prune + repair (chat-state maintenance) ──────────────────
        self._truncate_old_tool_results()

        # ── Pre-compact (85% token threshold) ────────────────────────
        self._auto_compact("pre-turn")

        # ── Slash commands ───────────────────────────────────────────
        cmd_result = self.command_registry.execute(user_message, {
            "engine": self, "registry": self.command_registry,
            "workspace_root": self._workspace_root,
        })
        if cmd_result is not None:
            self.messages.append({"role": "user", "content": user_message})
            self.messages.append({"role": "assistant", "content": cmd_result})
            self.chat_state.push_assistant(cmd_result)
            yield ToolCallEvent(type="text", content=cmd_result)
            yield ToolCallEvent(type="done")
            self._end_turn("completed")
            return cmd_result

        # ── User message (prompt boundary) ───────────────────────────
        self.messages.append({"role": "user", "content": user_message})
        self.chat_state.push_user(user_message)
        self.session_store.append_message(
            {"role": "user", "content": user_message})

        # ══════════════════════════════════════════════════════════════
        # MAIN TOOL-CALLING LOOP
        # ══════════════════════════════════════════════════════════════
        final_text = ""
        for round_idx in range(1, self.MAX_TOOL_ROUNDS + 1):
            self._rounds_used = round_idx
            self._turn.rounds_used = round_idx
            self.events.loop_started(round_idx)

            # ── Abort check ────────────────────────────────────────
            if self._abort_requested:
                yield ToolCallEvent(type="error", error="Turn interrupted")
                self._end_turn("cancelled", "mid_turn_abort")
                return final_text

            # ── Interjection drain (between tool batches) ──────────
            for interjection in self.interjections.drain():
                self.messages.append({
                    "role": "user", "content": interjection,
                    "synthetic": True})
                yield ToolCallEvent(type="reminder",
                                    content="Interjection received "
                                            "mid-turn")

            # ── Mid-loop compaction (85% token threshold) ──────────
            self._auto_compact("mid-loop")

            # ── Tool definitions (toolset-preset filtered) ─────────
            if self._cached_tool_defs is None:
                self._cached_tool_defs = \
                    self.tool_bridge.get_tool_definitions(
                        self._model_id or "")
            tool_defs = self._cached_tool_defs

            # ── Sampling (with retry + doom-loop + breaker) ────────
            self.events.phase_changed(TurnPhase.WaitingForModel)
            if not self.breaker.allow_request():
                yield ToolCallEvent(type="error",
                                    error="Provider circuit breaker open — "
                                          "try again shortly")
                self._end_turn("errored")
                return final_text

            sample_gen = self._sample_with_retries(tool_defs)
            try:
                while True:
                    delta = next(sample_gen)
                    if delta is not None:
                        yield delta
            except StopIteration as e:
                msg, stream_usage, streamed_text = e.value
            except _TurnInterrupted:
                yield ToolCallEvent(type="error", error="Turn interrupted")
                self._end_turn("cancelled", "mid_turn_abort")
                return final_text
            except Exception as e:
                self.breaker.record(Outcome.Error)
                logger.exception("LLM call failed")
                yield ToolCallEvent(type="error", error=str(e))
                self._end_turn("errored")
                return final_text
            self.breaker.record(Outcome.Success)

            # ── Token tracking ─────────────────────────────────────
            if hasattr(msg, "usage") and msg.usage:
                used = msg.usage.total_tokens
                self._session_tokens += used
                self._turn.tokens_used += used
                self.chat_state.record_tokens(used)
                if self.goal_manager.active_goal:
                    self.goal_manager.add_tokens(
                        self.goal_manager.active_goal.goal_id, used)
                yield ToolCallEvent(type="usage", usage={
                    "tokens": used, "total": self._session_tokens})

            choice = msg.choices[0] if msg is not None else None
            if choice is None:
                yield ToolCallEvent(type="error",
                                    error="LLM returned empty response")
                self._end_turn("errored")
                return final_text
            response_text = choice.message.content or ""

            # ── Doom-loop detection ────────────────────────────────
            tool_signature = []
            if choice.message.tool_calls:
                tool_signature = [
                    {"function": {"name": tc.function.name,
                                  "arguments": tc.function.arguments}}
                    for tc in choice.message.tool_calls]
            if self.doom_loop.record(response_text, tool_signature):
                self.messages = append_reminder_block(
                    self.messages, self.doom_loop.recovery_prompt())
                yield ToolCallEvent(type="reminder",
                                    content="Doom loop detected — "
                                            "recovery injected")

            # ══════════════════════════════════════════════════════════
            # TOOL CALLS — permission-gated, hook-gated, hunk-tracked
            # ══════════════════════════════════════════════════════════
            if choice.message.tool_calls:
                self.messages.append(self._build_assistant_msg(choice.message))

                batch_gen = self._execute_tool_batch(choice.message.tool_calls)
                try:
                    while True:
                        batch_event = next(batch_gen)
                        if batch_event is not None:
                            yield batch_event
                except StopIteration as e:
                    results = e.value

                # ── Tool results into the transcript (capped) ───────
                for call_id, name, result in results:
                    content = (result.prompt_text or result.output
                               or f"[Tool '{name}' completed with no output]")
                    content = cap_tool_output(content)
                    self.messages.append({
                        "role": "tool", "tool_call_id": call_id,
                        "content": content})
                    self.chat_state.push_tool_result(call_id, content)
                    self.session_store.append_message({
                        "role": "tool", "tool_call_id": call_id,
                        "content": content})

                # ── Laziness detection ──────────────────────────────
                self.laziness_detector.on_response(
                    response_text, [r[1] for r in results])
                if self.laziness_detector.is_stuck():
                    nudge = self.laziness_detector.get_recovery_nudge()
                    if nudge:
                        self.messages = append_reminder_block(
                            self.messages, nudge)
                        yield ToolCallEvent(type="reminder", content=nudge)
                        self.events.laziness_nudge_fired()

                if self.laziness_detector.is_fatal():
                    stuck_msg = (
                        "You are stuck in a web retry loop with no progress. "
                        "Summarize what you know and call task_complete NOW.")
                    self.messages = append_reminder_block(
                        self.messages, stuck_msg)
                    yield ToolCallEvent(type="reminder", content=stuck_msg)

                # ── Todo nudge ──────────────────────────────────────
                nudge = self.reminders.evaluate_todo_nudge()
                if nudge:
                    self.messages = append_reminder_block(
                        self.messages, nudge)
                    yield ToolCallEvent(type="reminder", content=nudge)

                # ── task_complete ───────────────────────────────────
                if any(n in ("task_complete", "TaskComplete")
                       for _, n, _ in results):
                    yield ToolCallEvent(type="text",
                                        content="Task completed.")
                    self.messages.append(
                        {"role": "assistant", "content": "Task completed."})
                    self._flush_memory_observations()
                    yield ToolCallEvent(type="done", usage={
                        "total_tokens": self._session_tokens,
                        "rounds": self._rounds_used})
                    self._end_turn("completed")
                    return "Task completed."

                if self.goal_manager.active_goal:
                    self.goal_manager.add_round(
                        self.goal_manager.active_goal.goal_id)
                continue

            # ══════════════════════════════════════════════════════════
            # TEXT RESPONSE — turn-end gates
            # ══════════════════════════════════════════════════════════
            self.messages.append({"role": "assistant", "content": response_text})
            if not streamed_text and response_text:
                yield ToolCallEvent(type="text", content=response_text)
            final_text = response_text

            self.laziness_detector.on_response(response_text, [])

            # ── Interjection parsing (model-authored [TASK_COMPLETE]) ─
            from .commands import parse_interjections
            for inj in parse_interjections(response_text):
                if inj.type == "task_complete":
                    yield ToolCallEvent(type="done", usage={
                        "total_tokens": self._session_tokens,
                        "rounds": self._rounds_used})
                    self._end_turn("completed")
                    return response_text

            # ── Stop gate hooks (block-and-continue protocol) ───────
            stop_result = self.hook_dispatcher.dispatch_stop(
                extra={"transcript": self.session_store.chat_history_path,
                       "final_response": response_text})
            if stop_result.decision == HookDecision.DENY:
                reason = (stop_result.block_reason
                          or "Stop hook requested continuation")
                self.messages.append({"role": "user", "content": reason,
                                      "synthetic": True})
                yield ToolCallEvent(type="reminder",
                                    content="Stop hook blocked — resuming")
                continue

            # ── Todo gate ───────────────────────────────────────────
            if self.mode in (AgentMode.AGENT, AgentMode.EDIT):
                gate = self.reminders.evaluate_todo_gate(
                    self._turn.tools_called)
                if gate:
                    if self._todo_gate_fires >= 2:
                        self.events.todo_gate_exhausted()
                    else:
                        self._todo_gate_fires += 1
                        self.messages = append_reminder_block(
                            self.messages, gate)
                        self.events.todo_gate_fired()
                        yield ToolCallEvent(type="reminder", content=gate)
                        continue

            # ── Completion requirement ──────────────────────────────
            requirement = self.definition.completion_requirement
            if (requirement is not None
                    and requirement.requires_task_complete_call
                    and "task_complete" not in self._turn.tools_called):
                self.messages = append_reminder_block(
                    self.messages,
                    "Your agent definition requires a task_complete "
                    "tool call before finishing. Call task_complete with "
                    "a summary of your work.")
                yield ToolCallEvent(type="reminder",
                                    content="Completion requirement: "
                                            "task_complete not yet called")
                continue

            yield ToolCallEvent(type="done", usage={
                "total_tokens": self._session_tokens,
                "rounds": self._rounds_used})
            self._end_turn("completed", last_message=response_text)
            return response_text

        # ── Max rounds exhausted ─────────────────────────────────────
        stats = (f"{self._rounds_used} rounds, "
                 f"{self._session_tokens:,} tokens used. "
                 f"Laziness level: {self.laziness_detector.current_level.value}.")
        final = (f"Maximum tool rounds ({self.MAX_TOOL_ROUNDS}) exhausted. "
                 f"{stats} Task may be incomplete — try a more focused prompt "
                 f"or break the task into smaller steps.")
        yield ToolCallEvent(type="text", content=final)
        yield ToolCallEvent(type="done", usage={
            "total_tokens": self._session_tokens,
            "rounds": self._rounds_used})
        self._end_turn("completed", "max_turns_reached")
        return final

    # ══════════════════════════════════════════════════════════════════
    # Sampling — bounded retries + streaming (xai-grok-sampler port)
    # ══════════════════════════════════════════════════════════════════

    def _sample_with_retries(self, tool_defs: list):
        """One sampling request with TransientRetryState bounded retries.

        Generator: yields text/thinking ToolCallEvents; the accumulated
        (msg, stream_usage, streamed_text) tuple arrives as the
        generator's return value (PEP 380).
        """
        while True:
            try:
                result = yield from self._stream_once(tool_defs)
                return result
            except Exception as e:
                if self._abort_requested:
                    raise        # never retry an aborted turn
                # Idle timeouts / stream errors are transient; retry
                # within the Rust bounds (3/step, 10/prompt, window).
                if not self.retry_state.allow_retry():
                    raise
                backoff = self.retry_state.backoff_seconds()
                logger.warning("transient sampling error (%s); retry %d "
                               "in %.1fs", e,
                               self.retry_state.prompt_retries, backoff)
                time.sleep(backoff)
                self.events.phase_changed(TurnPhase.WaitingForModel)
                yield ToolCallEvent(
                    type="reminder",
                    content=f"Retrying model request "
                            f"({self.retry_state.prompt_retries}/"
                            f"{self.retry_state.max_per_prompt})…")

    def _stream_once(self, tool_defs: list):
        """Stream one response; yields deltas, returns (msg, usage,
        streamed_text)."""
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
                try:
                    kind, data = next(stream)
                except StopIteration as e:
                    msg = e.value
                    break
                if self._abort_requested:
                    break          # mid-stream abort
                if kind == "text":
                    if not streamed_text:
                        self.events.first_token()
                    streamed_text = True
                    self.events.phase_changed(TurnPhase.StreamingText)
                    yield ToolCallEvent(type="text", content=data)
                elif kind == "thinking":
                    self.events.phase_changed(TurnPhase.StreamingReasoning)
                    yield ToolCallEvent(type="thinking", content=data)
                elif kind == "usage":
                    stream_usage = data
        except StopIteration:
            pass
        if self._abort_requested:
            raise _TurnInterrupted()
        if msg is not None and msg.usage is None and stream_usage > 0:
            msg._usage_total = stream_usage
        return msg, stream_usage, streamed_text

    # ══════════════════════════════════════════════════════════════════
    # Tool batch — permission → hook gate → serialized/concurrent exec
    # ══════════════════════════════════════════════════════════════════

    def _execute_tool_batch(self, tool_calls):
        """execute_tool_calls port: PreToolUse gate, permission event,
        dispatch with same-file serialization; hunk tracking on edits.

        Generator: yields tool_call events (queued) then tool_result
        events; the results list arrives as the return value.
        """
        calls = []
        for tc in tool_calls:
            name = tc.function.name
            try:
                raw_args = json.loads(tc.function.arguments)
            except json.JSONDecodeError:
                raw_args = {}
            calls.append({"call_id": tc.id, "name": name, "args": raw_args})
            yield ToolCallEvent(type="tool_call", tool=name,
                                args=raw_args, tool_call_id=tc.id)

        # Same-file calls serialized behind per-path locks; the rest
        # run concurrently (FuturesOrdered semantics).
        results = run_tool_calls(
            calls, self._dispatch_one_tool, parallel=True)
        results = [r for r in results if r is not None]

        for call_id, name, result in results:
            yield ToolCallEvent(type="tool_result", tool=name,
                                content=(result.prompt_text or result.output),
                                tool_call_id=call_id,
                                data=result.to_dict() if result.is_error
                                else None)
        return results

    def _dispatch_one_tool(self, call: dict) -> Optional[tuple]:
        """One tool call: permission → hook → execution → hunk record."""
        call_id, name, raw_args = call["call_id"], call["name"], call["args"]
        self._turn.tools_called.append(name)
        self.events.phase_changed(TurnPhase.ToolExecution)
        self.events.tool_started(name, call_id)

        # ── Permission check ───────────────────────────────────────
        perm = self.permission_checker.check(name, raw_args)
        if perm.decision == PermissionDecision.DENY:
            self.events.permission_resolved("denied")
            self.events.tool_completed(name, call_id=call_id,
                                       outcome="denied")
            return (call_id, name,
                    ToolRunResult(output=f"Denied: {perm.reason}",
                                  is_error=False))

        # ── PreToolUse hook gate (Allow/Ask/Deny/Defer) ────────────
        hook_decision = self.hook_dispatcher.dispatch_pre_tool(name, raw_args)
        if hook_decision == HookDecision.DENY:
            self.events.tool_completed(name, call_id=call_id,
                                       outcome="hook_denied")
            return (call_id, name,
                    ToolRunResult(output="Denied by hook"))

        # ── Execute (permission events tracked) ────────────────────
        if hook_decision == HookDecision.ASK and not self._autopilot_enabled:
            self.events.permission_requested(name)
            # Headless: ask → deny (never hang)
            self.events.permission_resolved("denied_headless")
            self.events.tool_completed(name, call_id=call_id,
                                       outcome="denied")
            return (call_id, name,
                    ToolRunResult(output="[DENIED] Permission required "
                                          "(headless)"))

        result = self._execute_tool(name, raw_args, call_id)
        self.events.tool_completed(name, call_id=call_id,
                                   outcome="error" if result.is_error
                                   else "success")
        self.reminders.on_tool_call(name)

        # ── Hunk tracking for edit tools ───────────────────────────
        if name in self.EDIT_TOOLS:
            path = self._edited_path(name, raw_args)
            if path:
                before = self._read_file(path)
                after = self._read_file(path)
                if before is not None:
                    self.hunk_tracker.record_agent_write(path, before,
                                                         after or before)
                    self.chat_state.note_edited_path(path)
                    self._turn.edits_made += 1

        return (call_id, name, result)

    def _execute_tool(self, name: str, raw_args: dict,
                      call_id: str) -> ToolRunResult:
        """Dispatch through the Grok ToolBridge (guardrail envelope)."""
        start = time.time()
        try:
            from tools.copilot.tool_base import ToolContext as TcCtx
            tctx = TcCtx(
                workspace_root=self._workspace_root,
                session_id=self._turn.turn_id,
                request_id=str(uuid.uuid4())[:8],
                agent_name="grok", cancelled=False,
            )
            output = asyncio.run(
                self.tool_bridge.call(name, raw_args, tctx,
                                     self._model_id or ""))
            return ToolRunResult(output=output, prompt_text=output,
                                 duration_ms=(time.time() - start) * 1000)
        except Exception as e:
            logger.exception("tool %s crashed", name)
            return ToolRunResult(
                output=f"[ERROR] Tool '{name}' crashed: {e}",
                is_error=True, duration_ms=(time.time() - start) * 1000)

    # ══════════════════════════════════════════════════════════════════
    # Compaction — full-replace at 85% token threshold
    # ══════════════════════════════════════════════════════════════════

    def _auto_compact(self, phase: str) -> bool:
        """Port of the host-side auto-compact trigger: used_tokens ≥
        85% × context window → PreCompact hooks → memory flush →
        full-replace summarization → PostCompact hooks + segment
        archive."""
        used = estimate_history_tokens(self.messages)
        if not exceeds_threshold(used, self.MAX_CONTEXT,
                                 AUTO_COMPACT_THRESHOLD_PERCENT):
            return False

        self.hook_dispatcher.dispatch(HookEvent.PRE_COMPACT)
        self.events.phase_changed(TurnPhase.WaitingForModel)

        # ── Memory flush turn (model writes to memory first) ──────
        if self.memory_dream.config.enabled:
            try:
                self.memory_dream.simple_dream(self.messages)
            except Exception:
                pass
        memory_ctx = self.memory_files.memory_context()
        if memory_ctx:
            self.messages = append_reminder_block(self.messages, memory_ctx)

        # ── Segment archive of the messages being compacted ───────
        split = select_turns_to_compact(self.messages, keep_tail_tokens=8000)
        if split < len(self.messages):
            try:
                self.segment_archive.write_segment(
                    self.messages[:split], keywords=phase,
                    detail=self._compact_detail)
            except Exception as e:
                logger.warning("segment archive failed: %s", e)

        # ── Full-replace compaction (LLM summary with retries) ────
        try:
            compacted, summary = apply_full_replace_compaction(
                self.messages, self.llm, system_prompt="You are Grok, a "
                "coding agent. Earlier conversation content has been "
                "compacted.")
            if compacted != self.messages and summary:
                self.messages[:] = compacted
                self.chat_state.last_compaction_prompt_index = \
                    self.chat_state.prompt_index
                self.hook_dispatcher.dispatch(HookEvent.POST_COMPACT)
                return True
        except Exception as e:
            logger.warning("full-replace compaction failed (%s) — "
                           "falling back to engine compaction", e)

        # ── Fallback: the two-pass CompactionEngine ────────────────
        if self.compaction_engine.needs_compaction(self.messages):
            self.messages[:] = self.compaction_engine.compact(self.messages)
            self.hook_dispatcher.dispatch(HookEvent.POST_COMPACT)
            return True
        return False

    # ══════════════════════════════════════════════════════════════════
    # Turn end + persistence
    # ══════════════════════════════════════════════════════════════════

    def _end_turn(self, outcome: str, category: str = "",
                  last_message: str = "") -> None:
        """Turn end: session event, hooks, summary, persistence."""
        self.events.turn_ended(outcome=outcome,
                               cancellation_category=category)
        self.events.reset_turn()
        self.hook_dispatcher.dispatch(HookEvent.SESSION_END)
        self.chat_state.end_turn_capture()
        self._turn_active = False
        # Persist the turn
        try:
            self.session_store.write_summary(
                last_message=last_message,
                total_tokens=self._session_tokens,
                model_id=self._model_id or "")
        except Exception as e:
            logger.debug("summary write failed: %s", e)
        try:
            self.active_sessions.unregister(self.session_store.session_id)
        except Exception:
            pass

    def _flush_memory_observations(self) -> None:
        """On task completion, note the outcome in workspace memory."""
        try:
            self.memory_files.append_observation(
                f"Task completed: {self.builtin_task_summary()}")
        except Exception as e:
            logger.debug("memory observation failed: %s", e)

    def builtin_task_summary(self) -> str:
        return (self.messages[-1].get("content", "")[:200]
                if self.messages and self.messages[-1].get("role")
                == "assistant" else "task completed")

    # ══════════════════════════════════════════════════════════════════
    # Helpers (pre-port kept)
    # ══════════════════════════════════════════════════════════════════

    def _truncate_old_tool_results(self) -> None:
        """Prune old tool results (chat-state PruningConfig port)."""
        self.chat_state.prune_old_tool_results()
        # repair dangling tool calls before sampling
        repaired = self.chat_state.repair_history()
        if repaired:
            logger.info("history repaired: %d dangling tool calls", repaired)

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

    @staticmethod
    def _edited_path(name: str, args: dict) -> str:
        """The file an edit tool touches (for hunk tracking)."""
        if name == "apply_patch":
            paths = args.get("paths") or args.get("files") or []
            if paths:
                return str(paths[0])
        for key in ("path", "file_path", "file"):
            if args.get(key):
                return str(args[key])
        return ""

    @staticmethod
    def _read_file(path: str) -> Optional[str]:
        try:
            return open(path, "r", encoding="utf-8",
                        errors="replace").read()
        except OSError:
            return None

    # ══════════════════════════════════════════════════════════════════
    # Goal Management (pre-port kept)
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
    # MCP (pre-port kept)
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
    # Diagnostics (pre-port kept)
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
            # New architecture subsystems
            "chat_state": {"messages": len(self.messages),
                           "prompt_index": self.chat_state.prompt_index,
                           "tokens": self._session_tokens},
            "retry_state": self.retry_state.stats(),
            "doom_loop": self.doom_loop.stats(),
            "hunks": self.hunk_tracker.summary(),
            "circuit_breaker": self.breaker.stats(),
            "memory": self.memory_files.stats(),
            "session_events": self.events.stats(),
            "segments": self.segment_archive.stats(),
            "interjections_pending": len(self.interjections),
            "session_id": self.session_store.session_id,
        }

    def __repr__(self) -> str:  # pragma: no cover
        return (f"GrokEngine(model={self._model_id!r}, "
                f"mode={self.mode.value}, tools={self.tool_count})")


# ── Factory ────────────────────────────────────────────────────────────

def create_engine(
    mode: str = "agent",
    autopilot: bool = False,
    preset: str = "",
    model: str = "",
    workspace_root: str = "",
) -> GrokEngine:
    """Create a configured GrokEngine (preset-aware)."""
    mode_map = {"ask": AgentMode.ASK, "edit": AgentMode.EDIT,
                "agent": AgentMode.AGENT, "plan": AgentMode.PLAN}
    agent_mode = mode_map.get(mode.lower(), AgentMode.AGENT)
    if preset:
        engine = GrokEngine.from_preset(preset, mode=agent_mode,
                                        autopilot=autopilot,
                                        workspace_root=workspace_root)
    else:
        engine = GrokEngine(mode=agent_mode, autopilot=autopilot,
                            workspace_root=workspace_root)
    if model:
        engine._model_id = model
    return engine
