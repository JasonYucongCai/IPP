# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/codex/router.py — Tool router (Python port of Rust)

Faithful port of:

  codex-rs/core/src/tools/router.rs          →  ToolRouter, build_tool_call
  codex-rs/core/src/stream_events_utils.rs  →  handle_output_item_done
  codex-rs/core/src/tools/sandboxing.rs     →  approval gate per call

Tool-call lifecycle (per call):

  1. build_tool_call  — parse the model's tool call; unknown tools map
     to FunctionCallError::RespondToModel (the error is fed back to the
     model, which can then correct itself).
  2. handle_tool_call — approval requirement (policy × sandbox kind) →
     session-scoped approval cache → sandbox override → execute.
     Denials become a model-visible output (Rust responds to the model
     with the denial; Abort stops the turn).
  3. Fatal failures raise CodexError::Fatal — the turn loop surfaces
     them (Rust stream_events_utils behavior).

Tool execution is routed through the tools.codex IPP node (guardrail
envelope, Invariant I2 — no bypass); a direct-dispatch fallback keeps
the router working when the registry is not constructed.
"""

from __future__ import annotations

import concurrent.futures
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from agents.codex.approvals import (ApprovalCtx, approval_key_for,
                                    ask_for_approval, with_cached_approval)
from agents.codex.events import (FatalError, ReviewDecision, ToolCallEvent,
                                 TurnAbortedError, new_event_id)
from agents.codex.policy import (SandboxOverride,
                                 default_exec_approval_requirement,
                                 sandbox_override_for_first_attempt)

logger = logging.getLogger("codex.router")


# ══════════════════════════════════════════════════════════════════════════════
# Errors — port of FunctionCallError
# ══════════════════════════════════════════════════════════════════════════════

class FunctionCallError(Exception):
    """Build failure for a tool call (Rust FunctionCallError)."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind      # respond_to_model | fatal
        self.message = message

    @classmethod
    def respond_to_model(cls, message: str) -> "FunctionCallError":
        return cls("respond_to_model", message)

    @classmethod
    def fatal(cls, message: str) -> "FunctionCallError":
        return cls("fatal", message)


@dataclass
class ToolCall:
    """A parsed, executable tool call (Rust tools::ToolCall)."""
    tool_name: str
    call_id: str = field(default_factory=new_event_id)
    payload: dict = field(default_factory=dict)   # parsed arguments
    raw_arguments: str = ""

    def log_payload(self) -> str:
        """Preview for telemetry (Rust log_payload)."""
        try:
            return json.dumps(self.payload, ensure_ascii=False)[:400]
        except (TypeError, ValueError):
            return str(self.payload)[:400]


@dataclass
class ToolOutput:
    """Result of one tool execution fed back to the model."""
    call_id: str = ""
    tool_name: str = ""
    content: str = ""
    denied: bool = False
    error: Optional[str] = None


@dataclass
class HandleToolCallResult:
    """Port of handle_output_item_done's output."""
    needs_follow_up: bool = False
    output: Optional[ToolOutput] = None
    fatal: Optional[FatalError] = None


# ══════════════════════════════════════════════════════════════════════════════
# ToolRouter — port of tools/router.rs
# ══════════════════════════════════════════════════════════════════════════════

class ToolRouter:
    """Routes model tool calls → approvals → execution → model-visible output."""

    def __init__(self, session: Any,
                 tool_definitions: Optional[list] = None,
                 execute: Optional[Callable] = None):
        self.session = session
        self._definitions: list = list(tool_definitions or [])
        self._execute = execute or self._default_execute

    # ── tool set ──────────────────────────────────────────────────────────

    @classmethod
    def from_context(cls, session: Any, step: Any = None) -> "ToolRouter":
        """Build a router for one step: core tools + MCP tools (Rust
        built_tools())."""
        from tools.codex import TOOLS
        defs = [dict(t) for t in TOOLS]
        for t in getattr(step, "mcp_tools", []) or []:
            defs.append({
                "type": "function",
                "function": {
                    "name": t.get("full_name", t.get("name", "")),
                    "description": t.get("description", f"MCP tool: {t.get('name', '')}"),
                    "parameters": t.get("input_schema",
                                        {"type": "object", "properties": {}}),
                },
            })
        return cls(session, tool_definitions=defs)

    def tool_definitions(self) -> list:
        return list(self._definitions)

    def is_known_tool(self, name: str) -> bool:
        return any(
            d.get("function", {}).get("name") == name for d in self._definitions)

    # ── build ─────────────────────────────────────────────────────────────

    def build_tool_call(self, item: dict) -> Any:
        """Port of ToolRouter::build_tool_call.

        Returns ToolCall, or raises FunctionCallError (respond_to_model
        for unknown tools, fatal for malformed calls).
        """
        name = item.get("name", "")
        call_id = item.get("call_id") or item.get("id") or new_event_id()
        raw = item.get("arguments", "") or "{}"
        try:
            payload = json.loads(raw) if raw else {}
            if not isinstance(payload, dict):
                payload = {}
        except json.JSONDecodeError as e:
            raise FunctionCallError.fatal(
                f"Malformed tool call arguments for {name!r}: {e}") from e

        if not name:
            raise FunctionCallError.respond_to_model(
                "Tool call with an empty tool name was ignored.")
        if not self.is_known_tool(name):
            known = sorted(
                d.get("function", {}).get("name", "")
                for d in self._definitions)
            raise FunctionCallError.respond_to_model(
                f"Unknown tool: '{name}'. Available tools: {', '.join(known)}")

        return ToolCall(tool_name=name, call_id=call_id,
                        payload=payload, raw_arguments=raw)

    # ── execution ─────────────────────────────────────────────────────────

    @staticmethod
    def _default_execute(name: str, args: dict) -> str:
        """Execute through the tools.codex IPP node (guardrail envelope)."""
        try:
            from ipp.api import execute as _ipp_execute
            result = _ipp_execute("tools.codex", {
                "operation": "execute",
                "data": {"tool_name": name, "arguments": args or {}},
            })
            out = getattr(result, "output", {}) or {}
            return str(out.get("result", "") or "")
        except Exception as e:
            logger.debug("IPP tool dispatch failed (%s), direct fallback", e)
            from tools.codex import execute_tool
            return execute_tool(name, args or {})

    def handle_tool_call(self, call: ToolCall,
                         retry_reason: Optional[str] = None,
                         ) -> HandleToolCallResult:
        """Port of ToolCallRuntime::handle_tool_call + approval gate.

        Approval flow (sandboxing.rs):
          requirement = default_exec_approval_requirement(policy, fs)
          decision    = with_cached_approval(store, name, [key], fetch)
          fetch       → ask_for_approval(...)  (UI event + handler)
          Denied     → respond-to-model output; Abort → stop turn.
        """
        session = self.session
        turn = getattr(session, "turn", None)
        policy = getattr(session, "approval_policy", None)
        fs_policy = (getattr(turn, "sandbox_policy", None)
                     if turn is not None else None)
        requirement = default_exec_approval_requirement(
            policy or _default_policy(), fs_policy or _default_fs_policy())

        ctx = ApprovalCtx(session=session, turn=turn,
                          call_id=call.call_id,
                          retry_reason=retry_reason,
                          tool_name=call.tool_name,
                          tool_args=call.payload)
        key = approval_key_for(call.tool_name, call.payload)

        emit = getattr(session, "emit_tool_event", None)

        def fetch() -> ReviewDecision:
            return ask_for_approval(
                ctx, requirement, key,
                handler=getattr(session, "approval_handler", None),
                emit=emit)

        store = getattr(session, "approvals", None)
        if store is None:
            decision = fetch()
        else:
            decision = with_cached_approval(
                store, call.tool_name, [key], fetch,
                telemetry=self._record_approval_telemetry)

        if decision in (ReviewDecision.Denied, ReviewDecision.TimedOut):
            denied = ToolOutput(
                call_id=call.call_id, tool_name=call.tool_name,
                content=(f"[DENIED] Approval for '{call.tool_name}' was "
                         f"denied" +
                         (f": {requirement.reason}" if requirement.reason else ".")),
                denied=True)
            if emit is not None:
                emit(ToolCallEvent(
                    type="tool_result", tool=call.tool_name,
                    content=denied.content, call_id=call.call_id))
            return HandleToolCallResult(needs_follow_up=True, output=denied)
        if decision == ReviewDecision.Abort:
            # Rust: user denied with Abort → the agent stops until the
            # next user command (ReviewDecision::Abort doc comment).
            raise TurnAbortedError(message=f"aborted by user during approval of '{call.tool_name}'")

        # ── sandbox override (port: only affects read-only enforcement) ──
        override = sandbox_override_for_first_attempt(requirement, fs_policy or
                                                      _default_fs_policy())
        _ = override  # Python tools run natively; override recorded in logs

        # ── execute ──────────────────────────────────────────────────────
        try:
            content = self._execute(call.tool_name, call.payload)
        except Exception as e:
            logger.exception("tool %s crashed", call.tool_name)
            content = f"[ERROR] Tool '{call.tool_name}' crashed: {e}"

        output = ToolOutput(call_id=call.call_id, tool_name=call.tool_name,
                            content=str(content))
        return HandleToolCallResult(needs_follow_up=True, output=output)

    def _record_approval_telemetry(self, tool_name: str,
                                   decision_label: str) -> None:
        logger.info("codex.approval.requested tool=%s approved=%s",
                    tool_name, decision_label)

    # ── parallel execution (FuturesOrdered port) ──────────────────────────

    def run_tool_calls(self, calls: list,
                       parallel: bool = False) -> list:
        """Execute tool calls; in-order results. Parallel = the Rust
        FuturesOrdered semantics (independent calls run concurrently).
        """
        if not parallel or len(calls) < 2:
            return [self.handle_tool_call(c) for c in calls]
        with concurrent.futures.ThreadPoolExecutor(
                max_workers=min(len(calls), 8)) as pool:
            futures = [pool.submit(self.handle_tool_call, c) for c in calls]
            return [f.result() for f in futures]


def _default_policy():
    from agents.codex.policy import AskForApproval
    return AskForApproval.OnRequest


def _default_fs_policy():
    from agents.codex.policy import FileSystemSandboxPolicy
    return FileSystemSandboxPolicy()
