# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/codex/context.py — Turn/Step context snapshot (Python port of Rust)

Faithful port of:

  codex-rs/core/src/session/turn_context.rs  →  TurnContext
  codex-rs/core/src/session/step_context.rs  →  StepContext
  codex-rs/core/src/agents_md_manager.rs     →  load_project_docs
  codex-rs/features/                         →  FeatureFlags

A `TurnContext` is the per-turn snapshot the workflow control loop
reads (model info, approval policy, collaboration mode, cwd, feature
flags, timing). A `StepContext` is the per-sampling-request view:
Rust captures one so "context, advertised tools, and tool calls share
one request view" (session/turn.rs).
"""

from __future__ import annotations

import enum
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from agents.codex.events import CancellationToken


# ══════════════════════════════════════════════════════════════════════════════
# Collaboration mode — port of codex_protocol::config_types::CollaborationMode
# ══════════════════════════════════════════════════════════════════════════════

class ModeKind(enum.Enum):
    """Turn collaboration mode (Rust ModeKind)."""
    Agent = "agent"
    Ask = "ask"
    Plan = "plan"
    Edit = "edit"


@dataclass
class CollaborationMode:
    mode: ModeKind = ModeKind.Agent


# ══════════════════════════════════════════════════════════════════════════════
# Model info — port of the model-provider-info snapshot used by the turn
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ModelInfo:
    slug: str = ""
    provider: str = ""
    context_window: int = 1_000_000
    max_output_tokens: int = 8_192
    input_modalities: tuple = ("text",)


# ══════════════════════════════════════════════════════════════════════════════
# Feature flags — port of codex_features::Feature (subset used by the loop)
# ══════════════════════════════════════════════════════════════════════════════

class FeatureFlags:
    """Set-backed feature flags (Rust codex_features::Feature)."""

    DeferredExecutor = "deferred_executor"
    ConcurrentReasoningSummaries = "concurrent_reasoning_summaries"
    SequentialCutoffReasoningSummaries = "sequential_cutoff_reasoning_summaries"
    ItemIds = "item_ids"

    def __init__(self, *enabled: str):
        self._flags: set[str] = set(enabled)

    def enabled(self, feature: str) -> bool:
        return feature in self._flags

    def enable(self, feature: str) -> None:
        self._flags.add(feature)

    def disable(self, feature: str) -> None:
        self._flags.discard(feature)

    def enabled_features(self) -> list[str]:
        return sorted(self._flags)

    def __repr__(self) -> str:  # pragma: no cover
        return f"FeatureFlags({sorted(self._flags)!r})"


# ══════════════════════════════════════════════════════════════════════════════
# Turn timing — port of core/src/turn_timing.rs (sampling count, retries)
# ══════════════════════════════════════════════════════════════════════════════

class TurnTimingState:
    """Per-turn timing bookkeeping used by the sampling retry loop."""

    def __init__(self):
        self.turn_started_at: Optional[float] = None
        self.turn_completed_at: Optional[float] = None
        self.sampling_requests: int = 0
        self.sampling_retries: int = 0
        self.first_token_at: Optional[float] = None

    def begin_turn(self) -> None:
        self.turn_started_at = time.time()

    def complete_turn(self) -> None:
        self.turn_completed_at = time.time()

    def begin_sampling(self) -> None:
        self.sampling_requests += 1

    def record_sampling_retry(self) -> None:
        self.sampling_retries += 1

    def note_first_token(self) -> None:
        if self.first_token_at is None:
            self.first_token_at = time.time()

    @property
    def duration_ms(self) -> Optional[int]:
        if self.turn_started_at is None or self.turn_completed_at is None:
            return None
        return int((self.turn_completed_at - self.turn_started_at) * 1000)


# ══════════════════════════════════════════════════════════════════════════════
# TurnContext — port of codex-rs/core/src/session/turn_context.rs
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class TurnContext:
    """Per-turn snapshot of config/model/env the control loop reads.

    Back-compat with the pre-port TurnContext: turn_id / started_at /
    tools_called / tokens_used / approvals keep their old names.
    """
    model_info: ModelInfo = field(default_factory=ModelInfo)
    approval_policy: Any = None          # policy.AskForApproval
    collaboration_mode: CollaborationMode = field(
        default_factory=CollaborationMode)
    cwd: str = ""
    features: FeatureFlags = field(default_factory=FeatureFlags)
    sandbox_policy: Any = None           # policy.FileSystemSandboxPolicy
    reasoning_effort: Optional[str] = None
    reasoning_summary: Optional[str] = None
    service_tier: Optional[str] = None
    item_ids_enabled: bool = False
    # Back-compat fields (pre-port TurnContext):
    turn_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    started_at: float = field(default_factory=time.time)
    tools_called: list = field(default_factory=list)
    tokens_used: int = 0
    approvals: Any = None                # approvals.ApprovalStore

    def __post_init__(self):
        self.sub_id: str = self.turn_id
        self.timing = TurnTimingState()
        self.cancellation = CancellationToken()
        self.aborted: bool = False
        self._last_error: Optional[Exception] = None

    # ── properties used by the loop ──────────────────────────────────────

    @property
    def plan_mode(self) -> bool:
        return self.collaboration_mode.mode == ModeKind.Plan

    @property
    def effective_reasoning_effort(self) -> str:
        return self.reasoning_effort or "medium"

    def provider_stream_max_retries(self, default: int = 2) -> int:
        return default

    def check_cancelled(self) -> None:
        self.cancellation.throw_if_cancelled()


# ══════════════════════════════════════════════════════════════════════════════
# StepContext — port of codex-rs/core/src/session/step_context.rs
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class StepContext:
    """One sampling-request view: config + tools + env snapshot.

    Rust: "Capture once so context, advertised tools, and tool calls
    share one request view" (run_turn).
    """
    turn: TurnContext
    captured_at: float = field(default_factory=time.time)
    mcp_tools: list = field(default_factory=list)     # connected MCP tool defs
    config_snapshot: dict = field(default_factory=dict)

    @classmethod
    def capture(cls, turn: TurnContext, mcp_tools: Optional[list] = None,
                config_snapshot: Optional[dict] = None) -> "StepContext":
        return cls(
            turn=turn,
            mcp_tools=list(mcp_tools or []),
            config_snapshot=dict(config_snapshot or {}),
        )


# ══════════════════════════════════════════════════════════════════════════════
# Project docs — port-lite of agents_md_manager.rs (AGENTS.md / CLAUDE.md)
# ══════════════════════════════════════════════════════════════════════════════

_AGENTS_MD_NAMES = ("AGENTS.md", "CLAUDE.md")


def load_project_docs(cwd: str, workspace_root: str = "") -> str:
    """Load project instruction docs for base instructions (Rust agents_md).

    Searches the workspace root (then cwd) for AGENTS.md / CLAUDE.md and
    returns their combined content as a system-visible preamble block.
    Empty string when none exist — the loop injects nothing.
    """
    roots: list[Path] = []
    for r in (workspace_root, cwd):
        if r:
            p = Path(r)
            if p.is_dir() and p not in roots:
                roots.append(p)
    parts: list[str] = []
    for root in roots:
        for name in _AGENTS_MD_NAMES:
            doc = root / name
            if doc.is_file():
                try:
                    text = doc.read_text(encoding="utf-8", errors="replace")
                    text = text.strip()
                    if text:
                        parts.append(f"# {name} (project instructions)\n{text}")
                except OSError:
                    continue
                break  # one doc per root (AGENTS.md preferred)
    return "\n\n".join(parts)
