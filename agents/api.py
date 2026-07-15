"""agents API — UNIFIED agent engine interface. Codex and Copilot on equal footing.

All engines register in the EngineRegistry the same way. No lazy wrappers,
no special treatment. Just query the registry.

Key exports:
  • get_engine_registry()      — discover/create engines by ID
  • create_engine(id, mode)    — convenience factory
  • EngineInfo                 — engine metadata dataclass

Backward-compatible types from the original Codex engine:
  • CodexEngine, ToolCallEvent, ApprovalDecision, TurnContext
"""

import logging
logger = logging.getLogger("codex.agents.api")

# ── Backward-compatible types ────────────────────────────────────────
from agents.codex import ToolCallEvent, ApprovalDecision, TurnContext

# ── Original Codex engine (still importable directly) ────────────────
from agents.codex.engine import CodexEngine as CodexEngineLegacy

# ── Enhanced Copilot engine (also importable directly) ───────────────
from agents.copilot.engine import CodexEngine as CodexEngineEnhanced

# ── Use enhanced as the default CodexEngine ──────────────────────────
CodexEngine = CodexEngineEnhanced

# ── Registry ─────────────────────────────────────────────────────────
from agents.registry import (
    EngineRegistry, EngineInfo, get_engine_registry,
)


def create_engine(engine_id="", mode="agent", autopilot=False):
    """Create an engine from the registry.

    Args:
        engine_id: 'copilot', 'codex', etc. Empty = default.
        mode: 'ask', 'edit', 'agent', 'plan'.
        autopilot: Enable auto-continue.
    """
    return get_engine_registry().create(
        engine_id=engine_id, mode=mode, autopilot=autopilot,
    )


__all__ = [
    "EngineRegistry", "EngineInfo", "get_engine_registry",
    "CodexEngine", "create_engine",
    "CodexEngineLegacy", "CodexEngineEnhanced",
    "ToolCallEvent", "ApprovalDecision", "TurnContext",
]
