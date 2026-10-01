# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
Codex Agent — Production Engine (Python port of the Codex CLI workflow loop)

This module is the FACADE over the ported Rust control loop:

  codex-rs/core/src/session/turn.rs   →  agents/codex/turn.py    run_turn,
                                          run_sampling_request,
                                          try_run_sampling_request
  codex-rs/core/src/session/          →  session.py, input_queue.py,
                                          compact.py, budget.py, hooks.py,
                                          context.py, world_state.py
  codex-rs/core/src/tools/            →  router.py, approvals.py,
                                          policy.py, diff_tracker.py
  codex-rs/protocol + agent/status.rs →  events.py

The engine keeps the pre-port public surface (chat, chat_stream,
run_task, reset, load_mcp_server, tool_count, total_tokens_used) so
the web UI, the CLI, agents.acp and the IPP executor keep working
unchanged. Streaming is progressive: the turn runs on a worker thread
(the Rust session is genuinely concurrent) and chat_stream drains the
event queue.

New control surface (Rust CodexThread):
  steer(text)  — buffer steering for the running turn (drained between
                 sampling requests)
  abort()      — cancel the active turn (→ TurnAborted, status
                 Interrupted)
  status       — AgentStatus derived from emitted events
  compact()    — manual compaction (CompactionReason::Manual)
"""

import logging
import os
import queue
import threading
from typing import Any, Callable, Generator, Optional

from config import Config
from LLMs.ipp_executor import IPPProvider
from tools.codex import TOOLS

from agents.codex.budget import TokenBudget
from agents.codex.compact import (CompactionPhase, CompactionReason,
                                  compact_history)
from agents.codex.context import (CollaborationMode, FeatureFlags, ModeKind,
                                  ModelInfo, TurnContext,
                                  load_project_docs)
from agents.codex.events import (AgentStatus, ApprovalDecision, ErrorEvent,
                                 ToolCallEvent, TurnAbortedError,
                                 TurnAbortedEvent)
from agents.codex.policy import (PermissionProfile,
                                 compatibility_sandbox_policy_for_permission_profile)
from agents.codex.session import Session, SessionConfig
from agents.codex.turn import run_turn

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
# TurnRunner — runs the turn loop on a worker thread; chat_stream drains it
# ══════════════════════════════════════════════════════════════════════════════

class TurnRunner:
    """Threaded driver of turn.run_turn with a queue-backed event stream."""

    _STOP = object()

    def __init__(self, session: Session, turn: TurnContext,
                 input_items: list, summarizer: Optional[Callable] = None):
        self._session = session
        self._turn = turn
        self._input = input_items
        self._summarizer = summarizer
        self._queue: "queue.Queue[Any]" = queue.Queue()
        self._error: Optional[Exception] = None
        self._aborted = False

    # ── emission (called from the turn thread) ───────────────────────────

    def emit(self, event: ToolCallEvent) -> None:
        self._queue.put(event)

    # ── turn thread ──────────────────────────────────────────────────────

    def run(self) -> None:
        session, turn = self._session, self._turn
        try:
            session.set_event_sink(self.emit)
            run_turn(session, turn, self._input, self.emit,
                     summarizer=self._summarizer)
        except TurnAbortedError as e:
            self._aborted = True
            session.emit(TurnAbortedEvent(
                turn_id=turn.turn_id, reason=e.reason))
        except Exception as e:
            self._error = e
            logger.exception("turn crashed")
            session.emit(ErrorEvent(message=str(e)))
        finally:
            try:
                if session.diff_tracker is not None:
                    session.emit(
                        session.diff_tracker.turn_diff_event(turn.turn_id))
                turn.timing.complete_turn()
            finally:
                session.set_event_sink(None)
                self._queue.put(self._STOP)

    # ── stream (called from the request thread) ──────────────────────────

    def events(self) -> Generator[ToolCallEvent, None, None]:
        while True:
            event = self._queue.get()
            if event is self._STOP:
                if self._error is not None and not self._aborted:
                    raise self._error
                return
            yield event


# ══════════════════════════════════════════════════════════════════════════════
# CodexEngine — facade over the ported workflow control loop
# ══════════════════════════════════════════════════════════════════════════════

class CodexEngine:
    """Production engine matching the Codex CLI workflow control loop.

    The agentic loop is NOT reimplemented here — it lives in
    agents/codex/turn.py (port of session/turn.rs). This class wires
    the Session, owns the system prompt / provider, and adapts the
    threaded event stream to the UI's generator contract.
    """

    # ── Constants (token budget shape) ──────────────────────────────────
    MAX_TOOL_ROUNDS: int = 15
    COMPACT_THRESHOLD: int = 200_000  # compact when <200K tokens remain
    MAX_CONTEXT: int = 1_000_000      # DeepSeek V4 1M context
    TRUNCATE_OLD_TOOL_CHARS: int = 300
    CURRENT_ROUND_MAX_RESULT_CHARS: int = 20_000

    def __init__(self, model: str = None, tools: list = None, *,
                 approval_policy: Any = None,
                 approval_handler: Optional[Callable] = None,
                 mode: str = "agent",
                 workspace_root: str = "",
                 provider: Any = None,
                 max_tool_rounds: Optional[int] = None,
                 parallel_tool_calls: bool = False,
                 permission_profile: Any = PermissionProfile.FullTrust,
                 auto_compact: bool = True,
                 summarizer: Optional[Callable] = None,
                 ):
        """Initialize the Codex engine.

        Args:
            model: DeepSeek model ID (default from Config)
            tools: Tool definitions (default from tools.codex.tools.TOOLS)
            approval_policy: AskForApproval policy (default OnRequest)
            approval_handler: blocking callback(AskForApprovalEvent,
                key=...) → ReviewDecision for interactive prompting
            mode: agent | ask | plan | edit (collaboration mode)
            provider: injected LLM provider (default IPPProvider — every
                call runs through the llms.api guardrail)
        """
        self.llm = provider or IPPProvider(model=model)
        self.model = self.llm.model
        self._tools = tools or TOOLS
        self._summarizer = summarizer
        self._mcp_processes: dict = {}
        self.mode = mode
        self._verbose = True
        self._temperature = Config.TEMPERATURE
        self._max_tokens = Config.MAX_TOKENS

        config = SessionConfig(
            model=self.model,
            approval_policy=approval_policy,
            permission_profile=permission_profile,
            workspace_root=workspace_root,
            parallel_tool_calls=parallel_tool_calls,
        )
        self._session = Session(
            provider=self.llm,
            config=config,
            system_prompt=CODEX_SYSTEM_PROMPT,
            approval_handler=approval_handler,
            max_tool_rounds=max_tool_rounds or self.MAX_TOOL_ROUNDS,
        )
        self._session.temperature = self._temperature
        self._session.max_tokens = self._max_tokens
        self._session.time_reminders = True
        self._session.token_budget = TokenBudget(
            full_context_window=self.MAX_CONTEXT,
            max_output_tokens=self._max_tokens,
            auto_compact_scope_limit=self.MAX_CONTEXT - self.COMPACT_THRESHOLD,
        )
        if not auto_compact:
            self._session.token_budget.auto_compact_scope_limit = \
                self.MAX_CONTEXT

    # ══════════════════════════════════════════════════════════════════════
    # Properties (pre-port surface kept)
    # ══════════════════════════════════════════════════════════════════════

    @property
    def messages(self) -> list:
        return self._session.messages

    @property
    def total_tokens_used(self) -> int:
        return self._session.total_tokens_used

    @property
    def tool_count(self) -> int:
        return len(self._tools) + len(self._session._mcp_tools)

    @property
    def status(self) -> AgentStatus:
        return self._session.status

    @property
    def _mcp_tools(self) -> list:
        return self._session._mcp_tools

    @_mcp_tools.setter
    def _mcp_tools(self, value: list) -> None:
        self._session._mcp_tools = list(value or [])

    @property
    def session(self) -> Session:
        """The underlying Session (advanced control surface)."""
        return self._session

    # ══════════════════════════════════════════════════════════════════════
    # Control surface (CodexThread port)
    # ══════════════════════════════════════════════════════════════════════

    def steer(self, content: str) -> None:
        """Steer the running turn — drained between sampling requests."""
        self._session.steer(content)

    def abort(self) -> None:
        """Interrupt the active turn (status → Interrupted)."""
        self._session.abort()

    def compact(self, keep_last: int = 10):
        """Manual compaction (CompactionReason::Manual)."""
        return compact_history(
            self._session,
            reason=CompactionReason.Manual,
            phase=CompactionPhase.Manual,
            keep_last=keep_last,
            summarizer=self._summarizer)

    # ══════════════════════════════════════════════════════════════════════
    # Public API (pre-port surface kept)
    # ══════════════════════════════════════════════════════════════════════

    def reset(self) -> None:
        """Reset session state for a fresh conversation."""
        self._session.reset()

    def run_task(self, task: str, verbose: bool = True) -> str:
        """Run a single task with fresh state. Returns the final text."""
        self.reset()
        return self.chat(task, verbose=verbose)

    def chat(self, message: str, verbose: bool = True) -> str:
        """Send a message, run the agentic loop, return the final text."""
        self._verbose = verbose
        final_text = ""
        for event in self.chat_stream(message):
            if event.type == "text":
                final_text += (event.content or "")
        return final_text

    def chat_stream(self, user_message: str) -> Generator[ToolCallEvent, None, None]:
        """Run the full workflow control loop, yielding ToolCallEvents.

        The turn loop (agents.codex.turn.run_turn — the port of
        session/turn.rs) runs on a worker thread; this generator drains
        its event queue progressively for the UI's SSE stream.
        """
        session = self._session

        # System prompt + project docs (Rust base instructions) on first use
        if not session.messages:
            self._seed_system_message()

        turn = self._new_turn()
        session.turn = turn
        # Stale steering from a finished turn must not leak into this one
        session.input_queue.clear_pending()

        runner = TurnRunner(session, turn,
                            [{"role": "user", "content": user_message}],
                            summarizer=self._summarizer)
        worker = threading.Thread(
            target=runner.run, daemon=True,
            name=f"codex-turn-{turn.turn_id}")
        worker.start()
        try:
            for event in runner.events():
                yield event
        finally:
            worker.join(timeout=2)

    # ══════════════════════════════════════════════════════════════════════
    # Turn construction
    # ══════════════════════════════════════════════════════════════════════

    def _new_turn(self) -> TurnContext:
        """Build the per-turn context snapshot (Rust TurnContext)."""
        mode_map = {"ask": ModeKind.Ask, "edit": ModeKind.Edit,
                    "agent": ModeKind.Agent, "plan": ModeKind.Plan}
        mode = mode_map.get(str(self.mode).lower(), ModeKind.Agent)
        cwd = os.getcwd()
        profile = getattr(self._session.config, "permission_profile", None) \
            or PermissionProfile.FullTrust
        turn = TurnContext(
            model_info=ModelInfo(
                slug=self.model,
                provider=getattr(self.llm, "provider_id", "deepseek"),
                context_window=self.MAX_CONTEXT,
                max_output_tokens=self._max_tokens),
            approval_policy=self._session.approval_policy,
            collaboration_mode=CollaborationMode(mode=mode),
            cwd=cwd,
            features=FeatureFlags(),
            sandbox_policy=(
                compatibility_sandbox_policy_for_permission_profile(
                    profile, cwd)),
            approvals=self._session.approvals,
        )
        turn.timing.begin_turn()
        return turn

    def _seed_system_message(self) -> None:
        """System prompt + AGENTS.md project docs (Rust base instructions)."""
        docs = load_project_docs(
            self._session.config.workspace_root or os.getcwd())
        content = CODEX_SYSTEM_PROMPT
        if docs:
            content += "\n\n" + docs
        # Ground the tool count — models hallucinate this otherwise.
        content += (f"\n\nYou have access to exactly {len(self._tools)} tools. "
                    f"For simple conversational questions, answer directly "
                    f"without calling tools.")
        self._session.messages.append({"role": "system", "content": content})

    # ══════════════════════════════════════════════════════════════════════
    # MCP (Model Context Protocol) Client — matches Rust codex_mcp
    # ══════════════════════════════════════════════════════════════════════

    def load_mcp_server(self, name: str, command: str = None,
                        env: dict = None) -> dict:
        """Connect to an MCP server via stdio and register its tools.

        Implements JSON-RPC 2.0: initialize → tools/list → register.
        Tools are prefixed mcp__{server}__{tool_name} and become part
        of the router's advertised tool set.
        """
        from mcp.client import MCPClient
        return MCPClient.connect_and_register(self, name, command, env)

    def _get_mcp_tool_definitions(self) -> list:
        """Tool definitions of all connected MCP servers."""
        definitions = []
        for tool in self._mcp_tools:
            definitions.append({
                "type": "function",
                "function": {
                    "name": tool["full_name"],
                    "description": tool.get("description",
                                            f"MCP tool: {tool['name']}"),
                    "parameters": tool.get("input_schema",
                                           {"type": "object", "properties": {}}),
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
            process.stdin.write(call_req)
            process.stdin.flush()
            deadline = _time.time() + 30
            while _time.time() < deadline:
                line = process.stdout.readline()
                if not line:
                    break
                try:
                    d = _json.loads(line)
                    if d.get("id") == 99:
                        contents = d.get("result", {}).get("content", [])
                        return "\n".join(
                            c.get("text", "")
                            for c in contents
                            if c.get("type") == "text"
                        ) or _json.dumps(d.get("result", {}))
                except Exception:
                    continue
            return "[ERROR] MCP tool call timed out (30s)"

        from tools import TOOL_MAP as _tool_map
        _tool_map[full_name] = handler

    def __repr__(self) -> str:  # pragma: no cover
        return (f"CodexEngine(model={self.model!r}, "
                f"status={self.status.value}, "
                f"tools={self.tool_count})")
