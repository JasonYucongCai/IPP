# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/claude/engine.py — ClaudeEngine: Claude Code Agentic Loop

Ported from: Anthropic Claude Code (reference surface: claude-code-main)

Claude architecture:
  - LLM: DeepSeekProvider (via LLMs/)
  - ClaudeToolBridge: wraps ToolRegistry + MCP, filtered by toolset
  - ClaudePromptBuilder: Claude Code-style composable prompts with CLAUDE.md
  - ClaudePermissionChecker: 6-mode tool gating + settings.json rules
  - ClaudeCompactionEngine: tail-keep context compaction with quality gates
  - ClaudeMemorySystem: CLAUDE.md hierarchical memory (user/project/local)
  - ClaudeHookSystem: 15 event types — ALL wired into the loop
    (SessionStart, UserPromptSubmit, PreToolUse, PostToolUse,
     PreCompact, PostCompact, Stop [block-and-continue protocol],
     SubagentStart/Stop/End, Notification, SessionEnd)
  - SubagentRuntime: isolated sub-agent turns (agents/*.md definitions,
    Subagent output format, SubagentStop feedback)
  - SkillLoader: SKILL.md catalog injected into the system prompt
  - TranscriptWriter: JSONL transcript (transcript_path handed to hooks)
  - ClaudeCommandRegistry: slash commands + interjection parsing

Control surface: steer(), abort(), notify(), run_subagent(), list_agents().

Usage:
    from agents.claude import ClaudeEngine
    engine = ClaudeEngine()
    engine.chat("Build a REST API")
    engine = ClaudeEngine.from_preset("claude-explore")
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
    ClaudeDefinition, PermissionMode, PromptAudience,
    get_toolset, get_builtin_agent,
)
from .permission import ClaudePermissionChecker, PermissionDecision
from .prompts import ClaudePromptBuilder, build_claude_prompt
from .compaction import ClaudeCompactionPolicy, ClaudeCompactionEngine
from .tool_bridge import ClaudeToolBridge, create_claude_tool_bridge
from .hooks import ClaudeHookSystem, HookDecision, HookEvent
from .commands import ClaudeCommandRegistry, create_default_registry
from .memory_claude import ClaudeMemorySystem, MemoryConfig
from .subagents import SubagentRuntime, SubagentResult
from .skills import SkillLoader
from .transcript import TranscriptWriter
from .settings import ClaudeSettingsLoader

logger = logging.getLogger("codex.claude.engine")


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
    """Streaming event emitted during Claude engine execution."""
    type: str  # start | tool_call | tool_result | text | done | error | compaction | approval | memory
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
    """Per-turn state tracking."""
    turn_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    started_at: float = field(default_factory=time.time)
    tools_called: list[str] = field(default_factory=list)
    tokens_used: int = 0
    approvals: OrderedDict = field(default_factory=OrderedDict)
    rounds_used: int = 0
    edits_made: int = 0


# ══════════════════════════════════════════════════════════════════════════════
# ClaudeEngine — Pure Claude, Claude Code Architecture
# ══════════════════════════════════════════════════════════════════════════════

class ClaudeEngine:
    """Claude Code agentic coding engine.

    Complete Claude Code architecture ported to Python:
      - Claude Code-style agentic loop (ALL 15 hook events wired)
      - CLAUDE.md hierarchical memory + SKILL.md skills catalog
      - Permission-gated tool dispatch (mode table + settings.json rules)
      - Context compaction with quality gates (PreCompact/PostCompact hooks)
      - Stop hooks with the block-and-continue protocol
      - Slash command registry
      - Sub-agent coordination (isolated turns, filtered tools)
      - JSONL transcript persistence
    """

    MAX_TOOL_ROUNDS: int = 25
    MAX_STOP_BLOCKS: int = 5       # bounded Stop-hook continuation loop
    MAX_CONTEXT: int = 1_000_000
    TRUNCATE_OLD_TOOL_CHARS: int = 300
    CURRENT_ROUND_MAX_RESULT_CHARS: int = 20_000

    # Tools routed through the sub-agent runtime when a matching agent
    # definition is registered (Claude Code Task tool semantics).
    SUBAGENT_TOOL_NAMES = (
        "spawn_agent", "task", "search_subagent", "explore_subagent",
        "execution_subagent",
    )

    def __init__(
        self,
        definition: Optional[ClaudeDefinition] = None,
        model: Optional[str] = None,
        mode: AgentMode = AgentMode.AGENT,
        autopilot: bool = False,
        workspace_root: str = "",
    ):
        # ── Agent definition ────────────────────────────────────────
        self.definition = (definition or get_builtin_agent("claude")
                          or ClaudeDefinition())
        self.mode = mode
        self._autopilot_enabled = autopilot
        self._workspace_root = workspace_root or str(Config.WORKSPACE_ROOT)

        # ── LLM (lazy) ─────────────────────────────────────────────
        self._model_id = model
        self._llm_provider = None

        # ── Tool Bridge (lazy) ─────────────────────────────────────
        self._tool_bridge: Optional[ClaudeToolBridge] = None
        self._mcp_tools: list[dict] = []
        self._mcp_processes: dict[str, Any] = {}

        # ── Conversation state ─────────────────────────────────────
        self.messages: list[dict] = []
        self._session_approvals: OrderedDict = OrderedDict()
        self._session_tokens: int = 0
        self._turn: Optional[TurnContext] = None
        self._rounds_used: int = 0

        # ── Control surface (steer/abort) ─────────────────────────
        self._pending_steer: list[str] = []
        self._abort_requested: bool = False
        self._session_active: bool = False

        # ── Claude subsystems (all Claude-native) ──────────────────
        self.permission = ClaudePermissionChecker(
            mode=self.definition.permission_mode)
        self.compaction = ClaudeCompactionEngine(
            policy=ClaudeCompactionPolicy.default_claude())
        self.memory = ClaudeMemorySystem(
            workspace_root=self._workspace_root,
            config=MemoryConfig(enabled=self.definition.load_claude_md))
        self.prompt_builder = ClaudePromptBuilder()

        # ── NEW Claude-native subsystems ────────────────────────────
        self.subagents = SubagentRuntime(self)
        self.subagents.load_from_workspace(self._workspace_root)
        self.skills = SkillLoader(self._workspace_root)
        self.skills.load()
        self.transcript = TranscriptWriter()
        self.settings = ClaudeSettingsLoader(self._workspace_root).load()
        self.permission.load_settings_rules(self.settings)

        # ── Optional subsystems (lazy init) ────────────────────────
        self._hook_system: Optional[ClaudeHookSystem] = None
        self._command_registry: Optional[ClaudeCommandRegistry] = None

        # ── Config ─────────────────────────────────────────────────
        self._temperature = Config.TEMPERATURE
        self._max_tokens = Config.MAX_TOKENS

    # ══════════════════════════════════════════════════════════════════
    # Factory Methods
    # ══════════════════════════════════════════════════════════════════

    @classmethod
    def from_preset(cls, preset_name: str, **kwargs) -> "ClaudeEngine":
        """Create a Claude engine from a named preset."""
        d = get_builtin_agent(preset_name)
        if not d:
            from .definition import CLAUDE_TOOLSET_PRESETS
            if preset_name in CLAUDE_TOOLSET_PRESETS:
                d = ClaudeDefinition(
                    name=preset_name,
                    description=f"Claude — {preset_name} preset",
                    toolset_preset=preset_name,
                )
            else:
                logger.debug(f"Unknown preset '{preset_name}', using 'claude'")
                d = get_builtin_agent("claude")
        return cls(definition=d, **kwargs)

    @classmethod
    def from_definition(cls, definition: ClaudeDefinition, **kwargs) -> "ClaudeEngine":
        """Create a Claude engine from a definition."""
        return cls(definition=definition, **kwargs)

    # ── Lazy properties ────────────────────────────────────────────

    @property
    def llm(self):
        if self._llm_provider is None:
            from LLMs.ipp_executor import IPPProvider
            model = self._model_id or self.definition.model_override_name or None
            self._llm_provider = IPPProvider(model=model)
            self.compaction.set_llm(self._llm_provider)
        return self._llm_provider

    @property
    def tool_bridge(self) -> ClaudeToolBridge:
        if self._tool_bridge is None:
            allowed = set(self.definition.tools or get_toolset(self.definition.toolset_preset))
            disallowed = set(self.definition.disallowed_tools)
            self._tool_bridge = create_claude_tool_bridge(
                allowed_tools=allowed,
                disallowed_tools=disallowed if disallowed else None)
        return self._tool_bridge

    @property
    def hook_system(self) -> ClaudeHookSystem:
        if self._hook_system is None:
            self._hook_system = ClaudeHookSystem(self._workspace_root)
            self._hook_system.load()
        return self._hook_system

    @property
    def command_registry(self) -> ClaudeCommandRegistry:
        if self._command_registry is None:
            self._command_registry = create_default_registry()
        return self._command_registry

    # ══════════════════════════════════════════════════════════════════
    # Public API
    # ══════════════════════════════════════════════════════════════════

    @property
    def tool_count(self) -> int:
        return self.tool_bridge.get_tool_count()

    @property
    def total_tokens_used(self) -> int:
        return self._session_tokens

    def set_mode(self, mode_str: str) -> None:
        """Switch agent mode."""
        mode_map = {
            "ask": AgentMode.ASK, "edit": AgentMode.EDIT,
            "agent": AgentMode.AGENT, "plan": AgentMode.PLAN,
        }
        self.mode = mode_map.get(mode_str.lower(), AgentMode.AGENT)

        pm_map = {
            "ask": PermissionMode.ASK, "edit": PermissionMode.ACCEPT_EDITS,
            "agent": PermissionMode.DEFAULT, "plan": PermissionMode.PLAN,
        }
        new_pm = pm_map.get(mode_str.lower(), PermissionMode.DEFAULT)
        self.permission.set_mode(new_pm)

    def reset(self) -> None:
        """Full reset of session state (fires SessionEnd if active)."""
        if self._session_active:
            try:
                self.hook_system.dispatch(HookEvent.SESSION_END)
            except Exception:
                logger.debug("SessionEnd hook dispatch failed", exc_info=True)
            self._session_active = False
        self.messages.clear()
        self._session_approvals.clear()
        self._session_tokens = 0
        self._turn = None
        self._rounds_used = 0
        self._pending_steer.clear()
        self._abort_requested = False
        self.permission.reset()
        self.compaction.reset()
        self.memory.reset()
        self._tool_bridge = None
        self._hook_system = None
        self._command_registry = None
        logger.debug("ClaudeEngine: full reset")

    def chat(self, message: str) -> str:
        """Chat with Claude, returning final text."""
        final_text = ""
        for event in self.chat_stream(message):
            if event.type == "text":
                final_text += (event.content or "")
        return final_text

    def run_task(self, task: str) -> str:
        """Run a single task with fresh context."""
        self.reset()
        return self.chat(task)

    # ══════════════════════════════════════════════════════════════════
    # Control surface (Claude Code Ctrl-C / steering equivalents)
    # ══════════════════════════════════════════════════════════════════

    def steer(self, content: str) -> None:
        """Steer the running turn — drained between model rounds."""
        self._pending_steer.append(content)

    def abort(self) -> None:
        """Request turn interruption — checked between model rounds."""
        self._abort_requested = True

    def notify(self, message: str) -> None:
        """Dispatch a Notification hook event (idle/waiting attention)."""
        self.hook_system.dispatch(
            HookEvent.NOTIFICATION,
            context={"message": message,
                     "transcript_path": self.transcript.path})

    # ── Sub-agents ────────────────────────────────────────────────────

    def list_agents(self) -> list[dict]:
        return self.subagents.list_agents()

    def run_subagent(self, name: str, task: str,
                     parent_context: str = "") -> SubagentResult:
        """Run one sub-agent turn synchronously (isolated context)."""
        return self.subagents.run(name, task,
                                  parent_context=parent_context)

    def _load_claude_md(self) -> str:
        """Load CLAUDE.md content from all tiers."""
        if not self.definition.load_claude_md:
            return ""
        return self.memory.load_all()

    # ── Transcript helper ──────────────────────────────────────────────

    def _record(self, msg: dict) -> None:
        """Append to BOTH the model-visible history and the transcript."""
        self.messages.append(msg)
        self.transcript.append(msg)

    # ══════════════════════════════════════════════════════════════════
    # Core Agentic Loop — Claude Code Pipeline (ALL hooks wired)
    # ══════════════════════════════════════════════════════════════════

    def chat_stream(self, user_message: str) -> Generator[ToolCallEvent, None, None]:
        """THE CLAUDE CODE AGENTIC LOOP.

        Claude Code pipeline:
          1. Load CLAUDE.md memory + SKILL.md catalog into context
          2. Build Claude Code system prompt
          3. UserPromptSubmit hooks (may add context)
          4. Check for slash commands
          5. Pre-compact (PreCompact/PostCompact hooks)
          6. LLM call → Permission check → ToolBridge dispatch
             (PreToolUse/PostToolUse hooks; sub-agent routing)
          7. Rewake drain (asyncRewake hooks)
          8. Stop hooks at completion — block-and-continue protocol
          9. Max-round exhaust → graceful stop
        """
        self._abort_requested = False
        yield ToolCallEvent(type="start", content="Starting Claude agent...")

        # ── Load CLAUDE.md memory + skills catalog ──────────────────
        claude_md = ""
        skills_section = ""
        if not self.messages:
            claude_md = self._load_claude_md()
            if claude_md:
                yield ToolCallEvent(type="memory",
                                   content=f"Loaded CLAUDE.md ({len(claude_md)} chars)")
            skills_section = self.skills.catalog_section()
            if skills_section:
                yield ToolCallEvent(type="memory",
                                   content=f"Loaded {len(self.skills)} skill(s)")

        # ── Build Claude system prompt ──────────────────────────────
        if not self.messages:
            prompt = build_claude_prompt(
                definition=self.definition,
                audience=PromptAudience.PRIMARY,
                mode=self.mode.value,
                workspace_root=self._workspace_root,
                claude_md_content=claude_md,
            )
            # Ground the tool count — models hallucinate this otherwise.
            prompt = (prompt.rstrip()
                      + f"\n\nYou have access to exactly "
                        f"{len(self.tool_bridge.get_tool_definitions(self._model_id or ''))} "
                        f"tools. For simple conversational questions, "
                        f"answer directly without calling tools.")
            if skills_section:
                prompt = prompt.rstrip() + "\n\n" + skills_section
            self._record({"role": "system", "content": prompt})
            logger.debug(f"Claude prompt: {len(prompt)} chars, "
                        f"toolset={self.definition.toolset_preset}")

        # ── SessionStart + UserPromptSubmit hooks ───────────────────
        self.hook_system.dispatch(HookEvent.SESSION_START)
        self._session_active = True

        additional_context = self._dispatch_user_prompt_submit(user_message)
        if additional_context:
            self.messages[0]["content"] = (
                self.messages[0]["content"] + "\n\n" + additional_context)
            self.transcript.append(self.messages[0])

        # ── Turn init ───────────────────────────────────────────────
        self._turn = TurnContext()
        self._rounds_used = 0
        self._truncate_old_tool_results()

        # ── Pre-compact (with PreCompact/PostCompact hooks) ─────────
        compact_msg = self._compact_with_hooks("pre-turn")
        if compact_msg:
            yield ToolCallEvent(type="compaction", content=compact_msg)

        # ── Check for slash commands ────────────────────────────────
        cmd_result = self.command_registry.execute(user_message, {
            "engine": self, "registry": self.command_registry,
            "workspace_root": self._workspace_root,
        })
        if cmd_result is not None:
            self._record({"role": "user", "content": user_message})
            self._record({"role": "assistant", "content": cmd_result})
            yield ToolCallEvent(type="text", content=cmd_result)
            yield ToolCallEvent(type="done")
            return

        # ── Add user message ────────────────────────────────────────
        self._record({"role": "user", "content": user_message})

        # ══════════════════════════════════════════════════════════════
        # MAIN TOOL-CALLING LOOP (while — allows Stop-hook continuation)
        # ══════════════════════════════════════════════════════════════
        round_idx = 0
        stop_blocks = 0
        while round_idx < self.MAX_TOOL_ROUNDS:
            round_idx += 1
            self._rounds_used = round_idx
            self._turn.rounds_used = round_idx

            # ── Abort check ─────────────────────────────────────────
            if self._abort_requested:
                yield ToolCallEvent(type="error", error="Turn interrupted")
                return

            # ── Steer drain (pending user input between rounds) ─────
            while self._pending_steer:
                steer_text = self._pending_steer.pop(0)
                self._record({"role": "user", "content": steer_text})

            # ── Rewake drain (asyncRewake hooks) ────────────────────
            rewakes = self.hook_system.drain_rewakes()
            for rewake in rewakes:
                content = (f"{rewake['summary']}\n{rewake['message']}\n"
                           f"{rewake['output']}")
                self._record({"role": "user", "content": content})
                yield ToolCallEvent(type="reminder", content=rewake["summary"])

            # ── Mid-loop compaction (with hooks) ────────────────────
            compact_msg = self._compact_with_hooks("mid-loop")
            if compact_msg:
                yield ToolCallEvent(type="compaction",
                                    content=compact_msg)

            # ── Tool definitions (filtered by agent's toolset) ──────
            tool_defs = self.tool_bridge.get_tool_definitions(
                self._model_id or "")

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
                streamed_text = False
                try:
                    while True:
                        kind, data = next(stream)
                        if self._abort_requested:
                            break      # mid-stream abort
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
                yield ToolCallEvent(type="error", error=str(e))
                break

            # ── Token tracking ──────────────────────────────────────
            if hasattr(msg, "usage") and msg.usage:
                used = msg.usage.total_tokens
                self._session_tokens += used
                self._turn.tokens_used += used
                yield ToolCallEvent(type="usage", usage={
                    "tokens": used, "total": self._session_tokens})

            choice = msg.choices[0]
            response_text = choice.message.content or ""

            # ══════════════════════════════════════════════════════════
            # TOOL CALLS — Claude permission-gated, bridge-dispatched
            # ══════════════════════════════════════════════════════════
            if choice.message.tool_calls:
                self._record(self._build_assistant_msg(choice.message))

                tool_results: list[tuple[str, str, str]] = []
                for tc in choice.message.tool_calls:
                    name = tc.function.name
                    try:
                        raw_args = json.loads(tc.function.arguments)
                    except json.JSONDecodeError:
                        raw_args = {}

                    self._turn.tools_called.append(name)

                    # ── Claude Permission Check (settings + mode) ──
                    perm = self.permission.check(name, raw_args)
                    if perm.decision == PermissionDecision.DENY:
                        yield ToolCallEvent(
                            type="approval", tool=name,
                            decision=ApprovalDecision.DENIED)
                        tool_results.append(
                            (name, f"Denied: {perm.reason}", tc.id))
                        self.hook_system.dispatch(
                            HookEvent.PERMISSION_DENIED,
                            tool_name=name,
                            context={"tool_name": name,
                                     "tool_input": raw_args,
                                     "reason": perm.reason})
                        continue

                    # ── Claude PreToolUse Hook (blocking) ───────────
                    hook_decision = self.hook_system.dispatch_pre_tool(
                        name, raw_args)
                    if hook_decision == HookDecision.DENY:
                        yield ToolCallEvent(
                            type="approval", tool=name,
                            decision=ApprovalDecision.DENIED)
                        tool_results.append(
                            (name, "Denied by hook", tc.id))
                        continue

                    # ── Execute: sub-agent routing or bridge ────────
                    yield ToolCallEvent(
                        type="tool_call", tool=name,
                        args=raw_args, tool_call_id=tc.id)

                    result_str = self._execute_tool(name, raw_args)

                    yield ToolCallEvent(
                        type="tool_result", tool=name,
                        content=result_str, tool_call_id=tc.id)

                    # ── PostToolUse hook ─────────────────────────────
                    self.hook_system.dispatch_post_tool(
                        name, raw_args, result_str)

                    tool_results.append((name, result_str, tc.id))

                    if name in ("write_file", "create_file",
                               "replace_string", "apply_patch",
                               "multi_replace_string", "create_directory"):
                        self._turn.edits_made += 1

                # ── Append tool results (full content for current round) ─
                for tname, result_str, tc_id in tool_results:
                    if not result_str or not result_str.strip():
                        result_str = f"[Tool '{tname}' completed with no output]"
                    if len(result_str) > self.CURRENT_ROUND_MAX_RESULT_CHARS:
                        result_str = (
                            result_str[:self.CURRENT_ROUND_MAX_RESULT_CHARS]
                            + f"\n...[truncated at {self.CURRENT_ROUND_MAX_RESULT_CHARS} chars, "
                            f"original was {len(result_str)} chars]"
                        )
                    self._record({
                        "role": "tool", "tool_call_id": tc_id,
                        "content": result_str,
                    })

                # ── Check for task_complete ──────────────────────────
                if any(n in ("task_complete", "TaskComplete")
                       for n, _, _ in tool_results):
                    yield ToolCallEvent(type="text",
                                       content="Task completed.")
                    self._record({
                        "role": "assistant",
                        "content": "Task completed."})
                    yield ToolCallEvent(type="done", usage={
                        "total_tokens": self._session_tokens,
                        "rounds": self._rounds_used})
                    return

                continue

            # ══════════════════════════════════════════════════════════
            # TEXT RESPONSE — already streamed progressively, just finalize
            # ══════════════════════════════════════════════════════════
            self._record({
                "role": "assistant", "content": response_text})

            # Providers that stream no deltas still owe the UI the reply
            if not streamed_text and response_text:
                yield ToolCallEvent(type="text", content=response_text)

            # ── Parse interjections ──────────────────────────────────
            from .commands import parse_interjections
            interjections = parse_interjections(response_text)
            for inj in interjections:
                if inj.type == "task_complete":
                    yield ToolCallEvent(type="done", usage={
                        "total_tokens": self._session_tokens,
                        "rounds": self._rounds_used})
                    return

            # ── Stop hooks — block-and-continue protocol ────────────
            block = self._run_stop_hooks()
            if block is not None:
                stop_blocks += 1
                if stop_blocks >= self.MAX_STOP_BLOCKS:
                    yield ToolCallEvent(
                        type="reminder",
                        content="Stop hooks kept blocking — giving up "
                                f"after {stop_blocks} continuations")
                else:
                    # The block reason is fed back as new input (the
                    # ralph-wiggum self-loop protocol)
                    self._record({"role": "user", "content": block})
                    yield ToolCallEvent(
                        type="reminder",
                        content="Stop hook requested continuation — "
                                "resuming")
                    continue

            yield ToolCallEvent(type="done", usage={
                "total_tokens": self._session_tokens,
                "rounds": self._rounds_used})
            return

        # ── Max rounds exhausted ─────────────────────────────────────
        yield ToolCallEvent(
            type="done",
            content=f"Max rounds ({self.MAX_TOOL_ROUNDS}) reached.",
            usage={"total_tokens": self._session_tokens,
                   "rounds": self._rounds_used})

    # ══════════════════════════════════════════════════════════════════
    # Hook helpers wired into the loop
    # ══════════════════════════════════════════════════════════════════

    def _dispatch_user_prompt_submit(self, prompt: str) -> str:
        """UserPromptSubmit hooks — may inject additional context.

        Real protocol: a hook may return JSON with
        hookSpecificOutput.additionalContext, which Claude Code appends
        to the context.
        """
        results = self.hook_system.dispatch(
            HookEvent.USER_PROMPT_SUBMIT,
            context={
                "prompt": prompt,
                "transcript_path": self.transcript.path,
                "cwd": self._workspace_root,
            })
        context_parts = []
        for result in results:
            if not result.output:
                continue
            try:
                data = json.loads(result.output)
                extra = (data.get("hookSpecificOutput", {})
                         .get("additionalContext", ""))
                if extra:
                    context_parts.append(extra)
            except json.JSONDecodeError:
                pass
        return "\n\n".join(context_parts)

    def _compact_with_hooks(self, phase: str) -> Optional[str]:
        """Run compaction wrapped in PreCompact/PostCompact hooks.

        Returns a compaction message when compaction ran, else None.
        """
        if not self.compaction.needs_compaction(self.messages):
            return None
        self.hook_system.dispatch(
            HookEvent.PRE_COMPACT,
            context={"trigger": phase,
                     "transcript_path": self.transcript.path})
        self.messages = self.compaction.compact(self.messages)
        self.hook_system.dispatch(
            HookEvent.POST_COMPACT,
            context={"trigger": phase,
                     "transcript_path": self.transcript.path})
        logger.info("context compacted (%s)", phase)
        return f"Context compacted ({phase})"

    def _run_stop_hooks(self) -> Optional[str]:
        """Dispatch Stop hooks; return the continuation prompt when a
        hook blocks (decision: block + reason)."""
        results = self.hook_system.dispatch_stop(
            transcript_path=self.transcript.path,
            stop_cause="turn_end")
        for result in results:
            if result.decision == HookDecision.DENY and result.block_reason:
                if result.system_message:
                    logger.info("Stop hook blocked: %s",
                                result.system_message)
                return result.block_reason
        return None

    # ══════════════════════════════════════════════════════════════════
    # Tool execution — bridge or sub-agent runtime
    # ══════════════════════════════════════════════════════════════════

    def _execute_tool(self, name: str, raw_args: dict) -> str:
        """Execute one tool call (sub-agent routing or tool bridge)."""
        if name in self.SUBAGENT_TOOL_NAMES:
            agent_name = raw_args.get("name", "")
            if agent_name and self.subagents.registry.get(agent_name):
                result = self.subagents.run(
                    agent_name,
                    raw_args.get("task", ""),
                    parent_context=raw_args.get("context", ""))
                return result.to_parent_format()

        from tools.copilot.tool_base import ToolContext as TcCtx
        tctx = TcCtx(
            workspace_root=self._workspace_root,
            session_id=self._turn.turn_id,
            request_id=str(uuid.uuid4())[:8],
            agent_name="claude", cancelled=False,
        )
        try:
            return asyncio.run(
                self.tool_bridge.call(name, raw_args, tctx,
                                     self._model_id or ""))
        except Exception as e:
            logger.exception("tool %s crashed", name)
            return f"[ERROR] Tool '{name}' crashed: {e}"

    # ── Internal helpers ──────────────────────────────────────────────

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

    def _build_assistant_msg(self, msg: Any) -> dict:
        """Build an assistant message dict from LLM response."""
        assistant_msg: dict = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            assistant_msg["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    },
                }
                for tc in msg.tool_calls
            ]
        return assistant_msg

    # ── MCP Integration ───────────────────────────────────────────────

    def load_mcp_server(self, name: str, command: str, args: list[str] = None) -> None:
        """Load tools from an MCP server."""
        try:
            from mcp import MCPClient
            import subprocess
            proc = subprocess.Popen(
                [command] + (args or []),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True,
            )
            client = MCPClient(proc)
            asyncio.run(client.initialize())
            tools = asyncio.run(client.list_tools())
            self._mcp_tools.extend(tools)
            self._mcp_processes[name] = proc
            self._tool_bridge = None  # Force rebuild
            logger.info(f"MCP server '{name}' loaded: {len(tools)} tools")
        except Exception as e:
            logger.error(f"Failed to load MCP server '{name}': {e}")


# ══════════════════════════════════════════════════════════════════════════════
# Factory
# ══════════════════════════════════════════════════════════════════════════════

def create_engine(
    mode: str = "agent",
    autopilot: bool = False,
    preset: str = "",
    model: str = "",
    workspace_root: str = "",
    **kwargs,
) -> ClaudeEngine:
    """Create a ClaudeEngine instance."""
    mode_enum = {"ask": AgentMode.ASK, "edit": AgentMode.EDIT,
                 "agent": AgentMode.AGENT, "plan": AgentMode.PLAN}
    agent_mode = mode_enum.get(mode.lower(), AgentMode.AGENT)

    if preset:
        engine = ClaudeEngine.from_preset(preset, mode=agent_mode,
                                          autopilot=autopilot,
                                          workspace_root=workspace_root)
    else:
        engine = ClaudeEngine(mode=agent_mode, autopilot=autopilot,
                              workspace_root=workspace_root)
    if model:
        engine._model_id = model
    return engine
