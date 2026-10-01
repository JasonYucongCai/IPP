# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/codex/approvals.py — Approval store + prompt flow (Python port of Rust)

Faithful port of codex-rs/core/src/tools/sandboxing.rs:

  ApprovalStore           →  session-scoped grant cache keyed by the
                             canonical JSON of the approval key
  with_cached_approval()  →  "all keys approved-for-session ⇒ skip
                             prompting; approved-for-session ⇒ store the
                             decision for each key individually so future
                             requests touching any subset can skip"
  ApprovalCtx             →  (session, turn, call_id, retry_reason)

The prompt itself (Rust AskForApproval event → Op::ExecApproval) is
realized as: an `approval` event pushed to the UI stream + a call to
the engine's `approval_handler` (blocking). Headless behavior (no
handler) auto-decides per policy so the platform never hangs.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from agents.codex.events import (AskForApprovalEvent, ReviewDecision,
                                 ToolCallEvent)
from agents.codex.policy import (AskForApproval, ExecApprovalRequirement,
                                 FileSystemSandboxKind)

logger = logging.getLogger("codex.approvals")


# ══════════════════════════════════════════════════════════════════════════════
# ApprovalStore — port of sandboxing.rs ApprovalStore
# ══════════════════════════════════════════════════════════════════════════════

def _serialize_key(key: Any) -> Optional[str]:
    """Serialize an approval key to its canonical cache form."""
    try:
        return json.dumps(key, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return None


class ApprovalStore:
    """Session-scoped cache of approval grants (Rust ApprovalStore).

    Keys are stored serialized so structurally-equal requests share
    grants across tools (shell + apply_patch use the same store).
    """

    def __init__(self):
        self._map: dict[str, ReviewDecision] = {}

    def get(self, key: Any) -> Optional[ReviewDecision]:
        s = _serialize_key(key)
        if s is None:
            return None
        return self._map.get(s)

    def put(self, key: Any, decision: ReviewDecision) -> None:
        s = _serialize_key(key)
        if s is not None:
            self._map[s] = decision

    def clear(self) -> None:
        self._map.clear()

    def __len__(self) -> int:
        return len(self._map)


# ══════════════════════════════════════════════════════════════════════════════
# Approval context
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ApprovalCtx:
    """Port of sandboxing.rs ApprovalCtx."""
    session: Any                                    # session.Session
    turn: Any                                       # context.TurnContext
    call_id: str = ""
    retry_reason: Optional[str] = None
    tool_name: str = ""
    tool_args: dict = field(default_factory=dict)


def _make_shell_key(command: str, cwd: str = "") -> dict:
    """Approval cache key for shell commands (Rust ExecToolApprovalKey-like)."""
    return {"tool": "shell_command", "command": command, "cwd": cwd}


def _make_patch_key(paths: list, tool_name: str) -> dict:
    """Approval cache key for file tools (apply_patch may touch many files)."""
    return {"tool": tool_name, "paths": sorted(str(p) for p in paths)}


def approval_key_for(tool_name: str, args: dict) -> Any:
    """Build the per-tool approval cache key (one key in most cases)."""
    if tool_name == "shell_command":
        return _make_shell_key(str(args.get("command", "")),
                               str(args.get("cwd", "")))
    if tool_name in ("apply_patch", "write_file", "read_file"):
        if tool_name == "apply_patch":
            paths = list(args.get("paths") or args.get("files") or [])
            if not paths:
                paths = [str(args.get("path", "patch"))]
        else:
            paths = [str(args.get("path", args.get("file_path", "")))]
        return _make_patch_key(paths, tool_name)
    return {"tool": tool_name, "args": args}


# ══════════════════════════════════════════════════════════════════════════════
# with_cached_approval — port of sandboxing.rs with_cached_approval
# ══════════════════════════════════════════════════════════════════════════════

def with_cached_approval(store: ApprovalStore,
                         tool_name: str,
                         keys: list,
                         fetch: Callable[[], ReviewDecision],
                         telemetry: Optional[Callable[[str, str], None]] = None,
                         ) -> ReviewDecision:
    """Session-scoped approval gate around a tool execution.

    Port semantics (from the Rust doc comment):
      - If ALL keys are already ApprovedForSession ⇒ skip prompting.
      - If the user approves for session ⇒ store the decision for EACH
        key individually so future requests touching any subset skip.
      - Empty keys ⇒ fetch directly (defensive).
    """
    if not keys:
        return fetch()

    already_approved = all(
        store.get(key) == ReviewDecision.ApprovedForSession for key in keys)

    if already_approved:
        return ReviewDecision.ApprovedForSession

    decision = fetch()

    if telemetry is not None:
        telemetry(tool_name, decision.to_opaque_string())

    if decision == ReviewDecision.ApprovedForSession:
        for key in keys:
            store.put(key, ReviewDecision.ApprovedForSession)

    return decision


# ══════════════════════════════════════════════════════════════════════════════
# ask_for_approval — the prompt realization of AskForApproval → ExecApproval
# ══════════════════════════════════════════════════════════════════════════════

def _headless_decision(requirement: ExecApprovalRequirement,
                       policy: Any) -> ReviewDecision:
    """Auto-decision when no interactive approval handler is installed.

    Never hangs: forbidden requirements are rejected; anything that
    would prompt in Rust is denied headlessly (safe default) — the
    engine can install an approval_handler to prompt interactively.
    """
    if requirement.is_forbidden:
        return ReviewDecision.Denied
    if requirement.is_skip:
        return ReviewDecision.Approved
    if isinstance(policy, tuple) or policy == AskForApproval.Granular:
        return ReviewDecision.Denied
    if policy == AskForApproval.Never:
        return ReviewDecision.Approved
    # OnRequest / UnlessTrusted with restricted FS and no handler:
    return ReviewDecision.Denied


def ask_for_approval(ctx: ApprovalCtx,
                     requirement: ExecApprovalRequirement,
                     key: Any,
                     handler: Optional[Callable[..., ReviewDecision]],
                     emit: Optional[Callable[[ToolCallEvent], None]] = None,
                     ) -> ReviewDecision:
    """Realize an approval prompt (Rust AskForApproval event flow).

    Emits an `approval` event into the UI stream and blocks on the
    engine's approval_handler. Without a handler, auto-decides per the
    policy (see _headless_decision) so tool calls in restricted mode
    degrade to model-visible denials instead of hanging.
    """
    reason = (requirement.reason
              or f"policy={getattr(ctx.session, 'approval_policy', '')!s}")
    if emit is not None:
        emit(ToolCallEvent(
            type="approval",
            tool=ctx.tool_name,
            args=ctx.tool_args,
            call_id=ctx.call_id,
            content=(f"Approval required for {ctx.tool_name}: "
                     + (reason or "")),
        ))
    if handler is not None:
        try:
            decision = handler(
                AskForApprovalEvent(
                    call_id=ctx.call_id,
                    tool_name=ctx.tool_name,
                    tool_args=dict(ctx.tool_args),
                    reason=reason,
                ),
                key=key,
            )
            if isinstance(decision, str):
                decision = ReviewDecision(decision)
            return decision
        except Exception as e:  # handler bugs must not wedge the turn
            logger.exception("approval handler failed")
            return ReviewDecision.Denied
    return _headless_decision(requirement,
                              getattr(ctx.session, "approval_policy", None))
