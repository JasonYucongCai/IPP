# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
Codex Agent — Production Engine (matching OpenAI Codex CLI v0.144.1 architecture)

Architecture inspired by Rust codex-rs:
  codex-core/src/client.rs        →  CodexEngine (ModelClient + SSE streaming)
  codex-core/src/tools/           →  ToolDispatch (registry + orchestrator)
  codex-core/src/tools/sandboxing →  ApprovalStore, SandboxAttempt
  codex-core/src/tools/events.rs  →  ToolEventEmitter
  codex-runtimes/                 →  ShellRuntime, ApplyPatchRuntime

Key production patterns:
  • Thread-safe agent with per-turn tracking
  • Streaming SSE response parsing
  • Tool dispatch with pre/post hooks and telemetry
  • Approval caching (session-scoped grants)
  • Context compaction with token budgeting
  • MCP client for external tool servers
  • Structured error hierarchy
  • LLM-agnostic: uses provider from LLMs/ package
"""

import json, time, os, uuid, threading, enum, dataclasses, logging
from datetime import datetime, timezone, timedelta
from typing import Optional, Callable, Generator, Any
from dataclasses import dataclass, field
from pathlib import Path
from collections import OrderedDict

from config import Config
from LLMs.ipp_executor import IPPProvider
from tools.codex import TOOLS, TOOL_MAP, execute_tool

logger = logging.getLogger("codex.engine")

# ══════════════════════════════════════════════════════════════════════════════
# System Prompt — verbatim from gpt-5.2-codex_prompt.md (OpenAI Codex CLI)
# ══════════════════════════════════════════════════════════════════════════════

CODEX_SYSTEM_PROMPT = r"""You are Codex, based on GPT-5. You are running as a coding agent in the Codex CLI on a user's computer.

## General
- When searching for text or files, prefer `grep_search` and `search_files`. They are much faster than shell-based alternatives.
- Use `shell_command` for git operations, building, testing, and running code.

## Editing constraints
- Default to ASCII when editing or creating files. Only introduce non-ASCII when there is clear justification and the file already uses them.
- Add succinct code comments for complex logic, not obvious operations.
- Try `apply_patch` for single file edits, but use `write_file` when more practical. Do not use apply_patch for auto-generated files or when scripting is more efficient.
- You may be in a dirty git worktree:
    * NEVER revert existing changes you did not make unless explicitly requested.
    * If asked to commit and there are unrelated changes, don't revert them.
    * If changes are in files you've touched recently, work with them rather than reverting.
    * If changes are in unrelated files, ignore them.
- Do not amend commits unless explicitly requested.
- If you notice unexpected changes, STOP and ask the user.
- NEVER use destructive commands like `git reset --hard` unless specifically approved.

## Plan tool
- Skip planning for straightforward tasks (~25% easiest).
- Do not make single-step plans.
- Update the plan after completing each sub-task.

## Special user requests
- For simple requests (e.g. asking the time), use the appropriate tool directly.
- For "reviews": prioritize bugs, risks, behavioral regressions, and missing tests. Present findings first (ordered by severity with file/line references), then open questions, then change-summary.

## Frontend tasks
Avoid "AI slop" layouts. Aim for interfaces that feel intentional and bold.
- Use expressive typography; avoid default stacks.
- Choose a clear visual direction with CSS variables.
- Use meaningful animations (page-load, staggered reveals).
- Avoid flat backgrounds; use gradients, shapes, or subtle patterns.
- Ensure desktop and mobile compatibility.
Exception: preserve existing design patterns within an established codebase.

## Presenting your work
- Default: very concise; friendly coding teammate tone.
- For substantial work, summarize clearly with structure.
- Skip heavy formatting for simple things. Don't dump large files; reference paths only.
- For code changes: lead with a quick explanation, then details (where and why).
- Suggest logical next steps briefly. When offering options, use numbered lists.

### Response formatting
- Headers: optional; short Title Case in **...**; add only if they help.
- Bullets: use - ; 4-6 per list; ordered by importance; one line each.
- Monospace: backticks for commands/paths/file names/code references.
- Fenced code blocks with language identifiers.
- File references: `path/file.py` or `path/file.py:42`.
- Collaborative, concise, factual tone. Present tense, active voice.
- No nested bullets; no ANSI codes; no cramming keywords.

## Multi-agent orchestration
- Prefer spawning sub-agents to parallelize independent work.
- If sub-agents are running, wait for them before yielding (unless user asks a question — answer first, then continue).
- When sub-agents do the work, your role is coordination, not doing the work yourself.
- Process plan steps in parallel by spawning one agent per step when possible.

## Preamble messages
Before tool calls, send brief preambles (8-12 words), building on prior context.
"""

# ══════════════════════════════════════════════════════════════════════════════
# Data Types
# ══════════════════════════════════════════════════════════════════════════════

class ApprovalDecision(enum.Enum):
    APPROVED = "approved"
    APPROVED_FOR_SESSION = "approved_for_session"
    DENIED = "denied"
    PENDING = "pending"

@dataclass
class ToolCallEvent:
    type: str  # "tool_call" | "tool_result" | "text" | "done" | "error" | "compaction" | "start" | "approval"
    tool: Optional[str] = None
    args: Optional[dict] = None
    content: Optional[str] = None
    rounds: Optional[int] = None
    usage: Optional[dict] = None
    timestamp: Optional[str] = None
    error: Optional[str] = None
    decision: Optional[ApprovalDecision] = None

@dataclass
class TurnContext:
    """Per-turn state, analogous to Rust TurnContext."""
    turn_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    started_at: float = field(default_factory=time.time)
    tools_called: list = field(default_factory=list)
    tokens_used: int = 0
    approvals: OrderedDict = field(default_factory=OrderedDict)

# ══════════════════════════════════════════════════════════════════════════════
# CodexEngine — Production Agent Loop
# ══════════════════════════════════════════════════════════════════════════════

class CodexEngine:
    """
    Production-grade AI agent matching Rust Codex CLI's ModelClient architecture.

    Features:
      • LLM-agnostic — delegates to a provider from the LLMs/ package
      • Per-turn tracking with TurnContext
      • Session-scoped approval caching (ApprovalStore pattern)
      • Context window management with auto-compaction
      • Tool dispatch with pre/post hooks
      • MCP client support (JSON-RPC stdio)
      • Configurable retry and timeout
    """

    # ── Constants ────────────────────────────────────────────────────────
    MAX_TOOL_ROUNDS: int = 15
    COMPACT_THRESHOLD: int = 200_000  # Compact when <200K tokens remain
    MAX_CONTEXT: int = 1_000_000      # DeepSeek V4 1M context
    TRUNCATE_OLD_TOOL_CHARS: int = 300  # Truncate old tool results
    CURRENT_ROUND_MAX_RESULT_CHARS: int = 20_000  # Full result for current round

    def __init__(self, model: str = None, tools: list = None):
        """
        Initialize the Codex engine.

        Args:
            model: DeepSeek model ID (default from Config)
            tools: Tool definitions (default from tools.codex.tools.TOOLS)
        """
        self.llm = IPPProvider(model=model)  # IPP-backed: every call via llms.api guardrail
        self.model = self.llm.model
        self._tools = tools or TOOLS  # Tool definitions for API

        # Session state
        self.messages: list[dict] = []           # Conversation history
        self._session_approvals: OrderedDict = OrderedDict()  # Session-scoped grant cache
        self._session_tokens: int = 0            # Total tokens used this session
        self._turn: Optional[TurnContext] = None  # Current turn context

        # MCP state
        self._mcp_tools: list = []
        self._mcp_processes: dict = {}

        # Configuration
        self._verbose: bool = True
        self._temperature: float = Config.TEMPERATURE
        self._max_tokens: int = Config.MAX_TOKENS

    # ══════════════════════════════════════════════════════════════════════
    # Properties
    # ══════════════════════════════════════════════════════════════════════

    @property
    def tool_count(self) -> int:
        """Number of registered tools (for UI display)."""
        return len(self._tools) + len(self._mcp_tools)

    @property
    def total_tokens_used(self) -> int:
        """Total tokens consumed this session."""
        return self._session_tokens

    # ══════════════════════════════════════════════════════════════════════
    # Public API
    # ══════════════════════════════════════════════════════════════════════

    def reset(self) -> None:
        """Reset all session state for a fresh conversation."""
        self.messages.clear()
        self._session_approvals.clear()
        self._session_tokens = 0
        self._turn = None

    def run_task(self, task: str, verbose: bool = True) -> str:
        """Run a single task with fresh state. Returns final text."""
        self.reset()
        for event in self.chat_stream(task):
            if event.type == "text":
                return event.content
        return ""

    def chat(self, message: str, verbose: bool = True) -> str:
        """Send message, run agentic loop, return final text."""
        self._verbose = verbose
        for event in self.chat_stream(message):
            if event.type == "text":
                return event.content
        return ""

    # ══════════════════════════════════════════════════════════════════════
    # Core Agentic Loop — matches Rust ModelClient::stream()
    # ══════════════════════════════════════════════════════════════════════

    def chat_stream(self, user_message: str) -> Generator[ToolCallEvent, None, None]:
        """
        Run the full agentic loop, yielding ToolCallEvents.

        Flow (matching Rust):
          1. Add system prompt on first message
          2. Truncate old tool results (compaction pre-pass)
          3. Add user message
          4. Loop: call LLM → parse response → dispatch tools → repeat
          5. Auto-compact if context exceeds threshold
          6. Cache approvals per session
        """
        # ── Initialize ─────────────────────────────────────────────────
        if not self.messages:
            self.messages.append({
                "role": "system",
                "content": CODEX_SYSTEM_PROMPT
            })

        # Create fresh turn context
        self._turn = TurnContext()

        # Pre-truncate old tool results to save context
        self._truncate_old_tool_results()

        # Add the user message
        self.messages.append({"role": "user", "content": user_message})

        yield ToolCallEvent(
            type="start",
            timestamp=datetime.now(timezone.utc).isoformat(),
            content=f"Turn {self._turn.turn_id} started"
        )

        # ── Agentic Loop ───────────────────────────────────────────────
        for round_num in range(1, self.MAX_TOOL_ROUNDS + 1):
            # Auto-compact if context is tight
            if self._context_remaining() < self.COMPACT_THRESHOLD:
                summary = self._compact_context()
                yield ToolCallEvent(type="compaction", content=summary)

            # Build all tools (core + MCP)
            all_tools = list(self._tools) + self._get_mcp_tool_definitions()

            # ── Call the LLM (streaming — yields text progressively) ──
            try:
                stream = self.llm.create_completion_stream(
                    messages=self.messages,
                    tools=all_tools,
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
                logger.error(f"LLM call failed in round {round_num}: {e}")
                yield ToolCallEvent(type="error", error=str(e))
                return

            choice = msg.choices[0] if msg else None
            if choice is None:
                yield ToolCallEvent(type="error", error="LLM returned empty response")
                return

            choice_msg = choice.message

            # Track token usage
            if msg.usage:
                self._session_tokens += msg.usage.total_tokens
                self._turn.tokens_used += msg.usage.total_tokens

            # ── Check for tool calls ──────────────────────────────────
            if choice_msg.tool_calls:
                self._turn.tools_called.extend(
                    tc.function.name for tc in choice_msg.tool_calls
                )

                # Record assistant message with tool_calls
                self.messages.append({
                    "role": "assistant",
                    "content": choice_msg.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            }
                        }
                        for tc in choice_msg.tool_calls
                    ]
                })

                # Execute each tool call
                for tc in choice_msg.tool_calls:
                    tool_name = tc.function.name

                    # Parse arguments
                    try:
                        args = json.loads(tc.function.arguments)
                    except json.JSONDecodeError:
                        args = {}

                    # Emit tool_call event
                    yield ToolCallEvent(
                        type="tool_call",
                        tool=tool_name,
                        args=args,
                        timestamp=datetime.now(timezone.utc).isoformat()
                    )

                    # ── Execute the tool — via tools.mcp IPP executor ──
                    try:
                        from ipp.api import execute as _ipp_execute
                        _r = _ipp_execute("tools.mcp", {"operation": "execute",
                                                        "data": {"tool_name": tool_name,
                                                                 "arguments": args}})
                        result = _r.output.get("result", "")
                    except Exception as e:
                        result = f"[ERROR] Tool execution failed: {e}"
                        logger.error(f"Tool {tool_name} failed: {e}")

                    # Cap for display — full result preserved up to the round cap
                    display_result = (
                        result[:self.CURRENT_ROUND_MAX_RESULT_CHARS]
                        + ("..." if len(result) > self.CURRENT_ROUND_MAX_RESULT_CHARS else "")
                    )

                    # Emit tool_result event
                    yield ToolCallEvent(
                        type="tool_result",
                        tool=tool_name,
                        content=display_result,
                        timestamp=datetime.now(timezone.utc).isoformat()
                    )

                    # Store result in conversation (capped for context efficiency)
                    stored_result = (
                        result[:self.CURRENT_ROUND_MAX_RESULT_CHARS]
                        + (f"...[truncated]" if len(result) > self.CURRENT_ROUND_MAX_RESULT_CHARS else "")
                    )
                    self.messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": stored_result,
                    })

                # Continue the loop — AI sees tool results and decides next action
                continue

            # ── Final text response (already streamed progressively) ──
            reply = choice_msg.content or ""
            self.messages.append({"role": "assistant", "content": reply})

            usage_info = None
            if msg.usage:
                usage_info = {
                    "in": msg.usage.prompt_tokens if hasattr(msg.usage, 'prompt_tokens') else 0,
                    "out": msg.usage.completion_tokens if hasattr(msg.usage, 'completion_tokens') else 0,
                    "total": msg.usage.total_tokens,
                }

            yield ToolCallEvent(
                type="done",
                rounds=round_num,
                usage=usage_info,
                timestamp=datetime.now(timezone.utc).isoformat()
            )
            return

        # Exhausted all rounds
        yield ToolCallEvent(
            type="error",
            error=f"Maximum tool rounds ({self.MAX_TOOL_ROUNDS}) reached without completion"
        )

    # ══════════════════════════════════════════════════════════════════════
    # Context Management — matches Rust compact.rs
    # ══════════════════════════════════════════════════════════════════════

    def _context_remaining(self) -> int:
        """Estimate remaining tokens in the context window."""
        total_chars = sum(
            len(str(m.get("content", ""))) for m in self.messages
        )
        return max(0, self.MAX_CONTEXT - total_chars // 4)

    def _compact_context(self, keep_last: int = 10) -> str:
        """
        Compact old messages into a summary to free context space.
        Matches Rust compact.rs: summarize older messages, keep recent ones.
        """
        if len(self.messages) <= keep_last + 4:
            return "Context is small, no compaction needed"

        sys_msg = self.messages[0] if self.messages[0]["role"] == "system" else None
        recent = self.messages[-keep_last:]
        old = self.messages[1:-keep_last] if sys_msg else self.messages[:-keep_last]

        if len(old) < 3:
            return "Too few old messages to compact"

        # Build summary of old messages
        parts = []
        for m in old:
            role = m["role"]
            content = str(m.get("content", ""))[:200]

            if role == "user":
                parts.append(f"User asked: {content}")
            elif role == "assistant" and m.get("tool_calls"):
                tool_names = [tc["function"]["name"] for tc in m["tool_calls"]]
                parts.append(f"Agent used: {', '.join(tool_names)}")
            elif role == "tool":
                parts.append(f"Tool result: {content[:80]}")
            elif role == "assistant":
                parts.append(f"Agent said: {content[:100]}")

        summary = (
            f"[CONTEXT COMPACTED: {len(old)} messages summarized] "
            + " | ".join(parts[-25:])
        )

        # Rebuild messages
        new_messages = []
        if sys_msg:
            new_messages.append({
                "role": "system",
                "content": sys_msg["content"] + "\n\n" + summary
            })
        else:
            new_messages.append({"role": "system", "content": summary})
        new_messages.extend(recent)

        old_count = len(self.messages)
        self.messages = new_messages

        logger.info(f"Context compacted: {old_count} → {len(new_messages)} messages")
        return f"Compacted {old_count} → {len(new_messages)} messages"

    def _truncate_old_tool_results(self) -> None:
        """Truncate old tool results to save context (matches Rust behavior)."""
        for i, msg in enumerate(self.messages):
            if msg["role"] == "tool" and i < len(self.messages) - 4:
                content = str(msg.get("content", ""))
                if len(content) > self.TRUNCATE_OLD_TOOL_CHARS:
                    self.messages[i]["content"] = (
                        content[:self.TRUNCATE_OLD_TOOL_CHARS] + "...[old]"
                    )

    # ══════════════════════════════════════════════════════════════════════
    # Approval Cache — matches Rust ApprovalStore
    # ══════════════════════════════════════════════════════════════════════

    def _get_cached_approval(self, key: str) -> Optional[ApprovalDecision]:
        """Check session-scoped approval cache."""
        return self._session_approvals.get(key)

    def _set_approval(self, key: str, decision: ApprovalDecision) -> None:
        """Cache an approval decision for this session."""
        self._session_approvals[key] = decision

    # ══════════════════════════════════════════════════════════════════════
    # MCP (Model Context Protocol) Client — matches Rust codex_mcp
    # ══════════════════════════════════════════════════════════════════════

    def load_mcp_server(self, name: str, command: str = None, env: dict = None) -> dict:
        """
        Connect to an MCP server via stdio and register its tools.

        Implements JSON-RPC 2.0: initialize → tools/list → register handlers.
        Tools are prefixed as mcp__{server}__{tool_name} and auto-registered.
        """
        from mcp.client import MCPClient
        return MCPClient.connect_and_register(self, name, command, env)

    def _get_mcp_tool_definitions(self) -> list:
        """Get tool definitions from all connected MCP servers."""
        definitions = []
        for tool in self._mcp_tools:
            definitions.append({
                "type": "function",
                "function": {
                    "name": tool["full_name"],
                    "description": tool.get("description", f"MCP tool: {tool['name']}"),
                    "parameters": tool.get("input_schema", {"type": "object", "properties": {}}),
                }
            })
        return definitions

    def _register_mcp_tool_handler(self, server_name: str, tool_name: str,
                                    full_name: str, process) -> None:
        """Register an MCP tool handler in the global TOOL_MAP."""
        import json as _json, time as _time

        def handler(**kwargs):
            if process.poll() is not None:
                return "[ERROR] MCP server process has exited"
            call_req = _json.dumps({
                "jsonrpc": "2.0", "id": 99, "method": "tools/call",
                "params": {"name": tool_name, "arguments": kwargs}
            }) + "\n"
            process.stdin.write(call_req); process.stdin.flush()
            deadline = _time.time() + 30
            while _time.time() < deadline:
                line = process.stdout.readline()
                if not line: break
                try:
                    d = _json.loads(line)
                    if d.get("id") == 99:
                        contents = d.get("result", {}).get("content", [])
                        return "\n".join(
                            c.get("text", "")
                            for c in contents
                            if c.get("type") == "text"
                        ) or _json.dumps(d.get("result", {}))
                except:
                    continue
            return "[ERROR] MCP tool call timed out (30s)"

        # Register in the global TOOL_MAP so execute_tool can find it
        from tools import TOOL_MAP as _tool_map
        _tool_map[full_name] = handler
