# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/claude/engine.py — ClaudeEngine: Claude Code Agentic Loop

Ported from: Anthropic Claude Code CLI (TypeScript → Python)

PURE Claude architecture:
  - LLM: DeepSeekProvider (via LLMs/)
  - ClaudeToolBridge: wraps ToolRegistry + MCP, filtered by toolset
  - ClaudePromptBuilder: Claude Code-style composable prompts with CLAUDE.md
  - ClaudePermissionChecker: 6-mode tool gating (Default/AcceptEdits/Plan/Yolo/Ask/Bypass)
  - ClaudeCompactionEngine: tail-keep context compaction with quality gates
  - ClaudeMemorySystem: CLAUDE.md hierarchical memory (user/project/local)
  - ClaudeHookSystem: 15 event types with PreToolUse blocking
  - ClaudeCommandRegistry: slash commands + interjection parsing

Usage:
    from agents.claude import ClaudeEngine
    engine = ClaudeEngine()
    engine.chat("Build a REST API")
    engine = ClaudeEngine.from_preset("claude-explore")
    engine = ClaudeEngine.from_preset("claude-plan")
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
      - Claude Code-style agentic loop
      - CLAUDE.md hierarchical memory
      - Permission-gated tool dispatch
      - Context compaction with quality gates
      - Hook system with 15 event types
      - Slash command registry
      - Sub-agent coordination
    """

    MAX_TOOL_ROUNDS: int = 25
    MAX_CONTEXT: int = 1_000_000
    TRUNCATE_OLD_TOOL_CHARS: int = 300
    CURRENT_ROUND_MAX_RESULT_CHARS: int = 20_000  # Full result for current round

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

        # ── Claude subsystems (all Claude-native) ──────────────────
        self.permission = ClaudePermissionChecker(
            mode=self.definition.permission_mode)
        self.compaction = ClaudeCompactionEngine(
            policy=ClaudeCompactionPolicy.default_claude())
        self.memory = ClaudeMemorySystem(
            workspace_root=self._workspace_root,
            config=MemoryConfig(enabled=self.definition.load_claude_md))
        self.prompt_builder = ClaudePromptBuilder()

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
        """Create a Claude engine from a named preset.

        Checks both builtin agents (claude, claude-explore, etc.) and
        toolset presets (claude-full, claude-agent, etc.).
        """
        d = get_builtin_agent(preset_name)
        if not d:
            # Check if it's a toolset preset name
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
            from LLMs.deepseek.provider import DeepSeekProvider
            model = self._model_id or self.definition.model_override_name or None
            self._llm_provider = DeepSeekProvider(model=model)
            self.compaction.set_llm(self._llm_provider)
        return self._llm_provider

    @property
    def tool_bridge(self) -> ClaudeToolBridge:
        if self._tool_bridge is None:
            # Always use the toolset preset — never expose all tools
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

        # Update permission mode to match
        pm_map = {
            "ask": PermissionMode.ASK, "edit": PermissionMode.ACCEPT_EDITS,
            "agent": PermissionMode.DEFAULT, "plan": PermissionMode.PLAN,
        }
        new_pm = pm_map.get(mode_str.lower(), PermissionMode.DEFAULT)
        self.permission.set_mode(new_pm)

    def reset(self) -> None:
        """Full reset of session state."""
        self.messages.clear()
        self._session_approvals.clear()
        self._session_tokens = 0
        self._turn = None
        self._rounds_used = 0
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

    def _load_claude_md(self) -> str:
        """Load CLAUDE.md content from all tiers."""
        if not self.definition.load_claude_md:
            return ""
        return self.memory.load_all()

    # ══════════════════════════════════════════════════════════════════
    # Core Agentic Loop — Claude Code Pipeline
    # ══════════════════════════════════════════════════════════════════

    def chat_stream(self, user_message: str) -> Generator[ToolCallEvent, None, None]:
        """THE CLAUDE CODE AGENTIC LOOP.

        Claude Code pipeline:
          1. Load CLAUDE.md memory into context
          2. Build Claude Code system prompt
          3. Check for slash commands
          4. Pre-compact context if needed
          5. LLM call → Permission check → ToolBridge dispatch
          6. Post-tool hooks
          7. Auto-compact between rounds
          8. Max-round exhaust → graceful stop
        """
        yield ToolCallEvent(type="start", content="Starting Claude agent...")

        # ── Load CLAUDE.md memory ───────────────────────────────────
        claude_md = ""
        if not self.messages:
            claude_md = self._load_claude_md()
            if claude_md:
                yield ToolCallEvent(type="memory",
                                   content=f"Loaded CLAUDE.md ({len(claude_md)} chars)")

        # ── Build Claude system prompt ──────────────────────────────
        if not self.messages:
            prompt = build_claude_prompt(
                definition=self.definition,
                audience=PromptAudience.PRIMARY,
                mode=self.mode.value,
                workspace_root=self._workspace_root,
                claude_md_content=claude_md,
            )
            self.messages.append({"role": "system", "content": prompt})
            logger.debug(f"Claude prompt: {len(prompt)} chars, "
                        f"toolset={self.definition.toolset_preset}")

        # ── Turn init ───────────────────────────────────────────────
        self._turn = TurnContext()
        self._rounds_used = 0

        # ── Truncate old tool results from previous turns ───────────
        self._truncate_old_tool_results()

        # ── Pre-compact ─────────────────────────────────────────────
        if self.compaction.needs_compaction(self.messages):
            self.messages = self.compaction.compact(self.messages)
            yield ToolCallEvent(type="compaction",
                               content="Context compacted (pre-turn)")

        # ── Check for slash commands ────────────────────────────────
        cmd_result = self.command_registry.execute(user_message, {
            "engine": self, "registry": self.command_registry,
            "workspace_root": self._workspace_root,
        })
        if cmd_result is not None:
            self.messages.append({"role": "user", "content": user_message})
            self.messages.append({"role": "assistant", "content": cmd_result})
            yield ToolCallEvent(type="text", content=cmd_result)
            yield ToolCallEvent(type="done")
            return

        # ── Add user message ────────────────────────────────────────
        self.messages.append({"role": "user", "content": user_message})

        # ── Dispatch SessionStart hooks ─────────────────────────────
        self.hook_system.dispatch(HookEvent.SESSION_START)

        # ══════════════════════════════════════════════════════════════
        # MAIN TOOL-CALLING LOOP
        # ══════════════════════════════════════════════════════════════
        for round_idx in range(1, self.MAX_TOOL_ROUNDS + 1):
            self._rounds_used = round_idx
            self._turn.rounds_used = round_idx

            # ── Mid-loop compaction ──────────────────────────────────
            if self.compaction.needs_compaction(self.messages):
                self.messages = self.compaction.compact(self.messages)
                yield ToolCallEvent(type="compaction")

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
                self.messages.append(
                    self._build_assistant_msg(choice.message))

                tool_results: list[tuple[str, str, str]] = []
                for tc in choice.message.tool_calls:
                    name = tc.function.name
                    try:
                        raw_args = json.loads(tc.function.arguments)
                    except json.JSONDecodeError:
                        raw_args = {}

                    self._turn.tools_called.append(name)

                    # ── Claude Permission Check ─────────────────────
                    perm = self.permission.check(name, raw_args)
                    if perm.decision == PermissionDecision.DENY:
                        yield ToolCallEvent(
                            type="approval", tool=name,
                            decision=ApprovalDecision.DENIED)
                        tool_results.append(
                            (name, f"Denied: {perm.reason}", tc.id))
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

                    # ── Execute via ClaudeToolBridge ────────────────
                    yield ToolCallEvent(
                        type="tool_call", tool=name,
                        args=raw_args, tool_call_id=tc.id)

                    from tools.copilot.tool_base import ToolContext as TcCtx
                    tctx = TcCtx(
                        workspace_root=self._workspace_root,
                        session_id=self._turn.turn_id,
                        request_id=str(uuid.uuid4())[:8],
                        agent_name="claude", cancelled=False,
                    )
                    result_str = asyncio.run(
                        self.tool_bridge.call(name, raw_args, tctx,
                                             self._model_id or ""))

                    yield ToolCallEvent(
                        type="tool_result", tool=name,
                        content=result_str, tool_call_id=tc.id)

                    # ── PostToolUse hook ─────────────────────────────
                    self.hook_system.dispatch_post_tool(
                        name, raw_args, result_str)

                    tool_results.append((name, result_str, tc.id))

                    # Track edits
                    if name in ("write_file", "create_file",
                               "replace_string", "apply_patch",
                               "multi_replace_string", "create_directory"):
                        self._turn.edits_made += 1

                # ── Append tool results (full content for current round) ─
                for tname, result_str, tc_id in tool_results:
                    # Guard against empty results — never pass empty to LLM
                    if not result_str or not result_str.strip():
                        result_str = f"[Tool '{tname}' completed with no output]"
                    # Cap at a reasonable max for current round (not 300 chars!)
                    if len(result_str) > self.CURRENT_ROUND_MAX_RESULT_CHARS:
                        result_str = (
                            result_str[:self.CURRENT_ROUND_MAX_RESULT_CHARS]
                            + f"\n...[truncated at {self.CURRENT_ROUND_MAX_RESULT_CHARS} chars, "
                            f"original was {len(result_str)} chars]"
                        )
                    self.messages.append({
                        "role": "tool", "tool_call_id": tc_id,
                        "content": result_str,
                    })

                # ── Check for task_complete ──────────────────────────
                if any(n in ("task_complete", "TaskComplete")
                       for n, _, _ in tool_results):
                    yield ToolCallEvent(type="text",
                                       content="Task completed.")
                    self.messages.append({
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
            self.messages.append({
                "role": "assistant", "content": response_text})

            # ── Parse interjections ──────────────────────────────────
            from .commands import parse_interjections
            interjections = parse_interjections(response_text)
            for inj in interjections:
                if inj.type == "task_complete":
                    yield ToolCallEvent(type="done", usage={
                        "total_tokens": self._session_tokens,
                        "rounds": self._rounds_used})
                    return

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

    # ── Internal helpers ──────────────────────────────────────────────

    def _truncate_old_tool_results(self) -> None:
        """Truncate tool results from previous turns to save context.

        Only truncates messages that are NOT in the last 5 positions
        (which include the current user message, assistant message,
        and the latest tool results). This preserves full tool output
        for the current round while keeping context manageable.
        """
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
        """Load tools from an MCP server.

        Args:
            name: Friendly name for the server.
            command: Command to launch the MCP server.
            args: Optional arguments for the command.
        """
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
    """Create a ClaudeEngine instance.

    Args:
        mode: agent mode (ask, edit, agent, plan).
        autopilot: Enable autopilot.
        preset: Named preset (claude, claude-explore, claude-plan, etc.).
        model: Model override.
        workspace_root: Workspace path.
    """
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
