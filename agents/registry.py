# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/registry.py — Generic Agent Engine Registry

Production-grade engine discovery & lifecycle. All engines register
here with metadata; the API and UI query the registry dynamically.

Architecture:
  EngineRegistry (singleton)
    ├── register(id, metadata, factory)     — called by each engine module
    ├── get(id) / list_all()                — query for API/UI
    ├── create(id, mode, autopilot)         — instantiate an engine
    └── get_default()                       — first registered engine

The web server and CLI read from this registry — no hardcoded engine names.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

logger = logging.getLogger("codex.registry")


# ---------------------------------------------------------------------------
# Engine metadata
# ---------------------------------------------------------------------------

@dataclass
class EngineInfo:
    """Metadata about a registered engine type."""
    id: str                              # Unique ID: "copilot", "codex", "claude", etc.
    name: str                            # Display name: "Copilot", "Codex", "Claude"
    description: str                     # One-line description
    tool_count: int = 0                  # Approximate tool count (may be lazy)
    enabled: bool = True                 # Whether this engine is available
    icon: str = "⚡"                     # Emoji icon
    mode_support: list[str] = field(default_factory=lambda: ["agent"])  # ask, edit, agent, plan
    autopilot_support: bool = False      # Whether autopilot is available
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_api_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "tool_count": self.tool_count,
            "enabled": self.enabled,
            "icon": self.icon,
            "mode_support": self.mode_support,
            "autopilot_support": self.autopilot_support,
            "metadata": self.metadata,
        }


# Factory function type
EngineFactory = Callable[..., Any]
# (mode: str = "agent", autopilot: bool = False) → engine instance


# ---------------------------------------------------------------------------
# Engine Registry
# ---------------------------------------------------------------------------

class EngineRegistry:
    """Central registry of all available agent engines.

    Usage:
        reg = get_engine_registry()
        reg.register("copilot", info, lambda **kw: create_engine(**kw))
        engines = reg.list_all()
        engine = reg.create("copilot", mode="agent")
    """

    def __init__(self):
        self._entries: dict[str, tuple[EngineInfo, EngineFactory]] = {}
        self._default_id: Optional[str] = None

    # ── Registration ─────────────────────────────────────────────────

    def register(
        self,
        engine_id: str,
        info: EngineInfo,
        factory: EngineFactory,
        *,
        set_default: bool = False,
    ) -> None:
        """Register an engine type.

        Args:
            engine_id: Unique identifier.
            info: Engine metadata.
            factory: Callable that creates an engine instance.
            set_default: Make this the default engine.
        """
        if engine_id in self._entries:
            logger.warning(f"Engine {engine_id!r} already registered, overwriting")
        self._entries[engine_id] = (info, factory)
        if set_default or self._default_id is None:
            self._default_id = engine_id
        logger.debug(f"Registered engine: {engine_id!r} ({info.name})")

    def unregister(self, engine_id: str) -> None:
        self._entries.pop(engine_id, None)
        if self._default_id == engine_id:
            self._default_id = next(iter(self._entries), None)

    # ── Queries ──────────────────────────────────────────────────────

    def get(self, engine_id: str) -> Optional[EngineInfo]:
        entry = self._entries.get(engine_id)
        return entry[0] if entry else None

    def get_factory(self, engine_id: str) -> Optional[EngineFactory]:
        entry = self._entries.get(engine_id)
        return entry[1] if entry else None

    def list_all(self) -> list[EngineInfo]:
        return [info for info, _ in self._entries.values()]

    def list_enabled(self) -> list[EngineInfo]:
        return [info for info, _ in self._entries.values() if info.enabled]

    def list_api(self) -> list[dict]:
        """Return API-compatible list of engine metadata."""
        return [info.to_api_dict() for info, _ in self._entries.values() if info.enabled]

    @property
    def default_id(self) -> str:
        return self._default_id or ""

    @property
    def count(self) -> int:
        return len(self._entries)

    # ── Instantiation ────────────────────────────────────────────────

    def create(
        self,
        engine_id: str = "",
        mode: str = "agent",
        autopilot: bool = False,
        **kwargs,
    ) -> Any:
        """Create an engine instance by ID.

        Args:
            engine_id: Engine ID. Empty string = default engine.
            mode: Agent mode (ask, edit, agent, plan).
            autopilot: Enable autopilot mode.
            **kwargs: Passed to the factory.

        Returns:
            An engine instance.

        Raises:
            ValueError: If engine_id is not registered.
        """
        eid = engine_id or self._default_id or ""
        if not eid:
            raise ValueError("No engine registered and no engine_id specified")

        _, factory = self._entries.get(eid, (None, None))
        if factory is None:
            available = ", ".join(self._entries.keys())
            raise ValueError(
                f"Unknown engine: {eid!r}. Available: {available}")

        return factory(mode=mode, autopilot=autopilot, **kwargs)

    # ── Maintenance ──────────────────────────────────────────────────

    def reset(self) -> None:
        self._entries.clear()
        self._default_id = None

    def get_summary(self) -> dict:
        return {
            "total_engines": self.count,
            "default": self._default_id,
            "engines": [info.to_api_dict() for info in self._entries.values()],
        }


# ── Singleton ─────────────────────────────────────────────────────────

_global_registry: Optional[EngineRegistry] = None


def get_engine_registry() -> EngineRegistry:
    global _global_registry
    if _global_registry is None:
        _global_registry = EngineRegistry()
        _register_builtin_engines(_global_registry)
    return _global_registry


def _register_builtin_engines(reg: EngineRegistry) -> None:
    """Register all built-in engines. Called once at first access."""

    # ── Copilot (enhanced) engine ──────────────────────────────────
    try:
        from agents.copilot.engine import create_engine as _create_copilot
        reg.register(
            "copilot",
            EngineInfo(
                id="copilot",
                name="Copilot",
                description="Enhanced engine with validation, hooks, autopilot, summarizer",
                tool_count=63,
                icon="⚡",
                mode_support=["ask", "edit", "agent", "plan"],
                autopilot_support=True,
            ),
            lambda **kw: _create_copilot(mode=kw.get("mode", "agent"),
                                         autopilot=kw.get("autopilot", False)),
            set_default=True,
        )
    except ImportError as e:
        logger.warning(f"Copilot engine not available: {e}")

    # ── Codex (legacy) engine ──────────────────────────────────────
    try:
        from agents.codex.engine import CodexEngine as _LegacyEngine
        reg.register(
            "codex",
            EngineInfo(
                id="codex",
                name="Codex",
                description="Original engine with 19 flat tools (backward-compatible)",
                tool_count=63,
                icon="🛠",
                mode_support=["agent"],
                autopilot_support=False,
            ),
            lambda **kw: _LegacyEngine(),
        )
    except ImportError as e:
        logger.warning(f"Codex engine not available: {e}")

    # ── Grok engine (SpaceXAI grok-build integration) ──────────────
    try:
        from agents.grok.engine import create_engine as _create_grok
        reg.register(
            "grok",
            EngineInfo(
                id="grok",
                name="Grok",
                description="SpaceXAI Grok engine — goal tracking, plan mode, toolset presets, two-pass compaction",
                tool_count=71,  # 63 base + 8 grok-specific
                icon="🚀",
                mode_support=["ask", "edit", "agent", "plan"],
                autopilot_support=True,
                metadata={
                    "presets": ["grok", "codex", "explore", "plan", "orchestrator", "concise", "ask"],
                    "features": ["goal_tracking", "plan_mode", "todo_reminders", "two_pass_compaction", "toolset_presets"],
                },
            ),
            lambda **kw: _create_grok(
                mode=kw.get("mode", "agent"),
                autopilot=kw.get("autopilot", False),
                preset=kw.get("preset", "grok"),
            ),
        )
    except ImportError as e:
        logger.warning(f"Grok engine not available: {e}")

    # ── Claude engine (Anthropic Claude Code integration) ──────────
    try:
        from agents.claude.engine import create_engine as _create_claude
        reg.register(
            "claude",
            EngineInfo(
                id="claude",
                name="Claude",
                description="Anthropic Claude Code engine — CLAUDE.md memory, 6 permission modes, hook system, compaction",
                tool_count=69,  # 63 base + 6 claude-specific
                icon="🧠",
                mode_support=["ask", "edit", "agent", "plan"],
                autopilot_support=True,
                metadata={
                    "presets": ["claude", "claude-explore", "claude-plan", "claude-agent", "claude-edit", "claude-orchestrator"],
                    "features": ["claude_md_memory", "permission_modes", "hook_system", "context_compaction", "toolset_presets"],
                },
            ),
            lambda **kw: _create_claude(
                mode=kw.get("mode", "agent"),
                autopilot=kw.get("autopilot", False),
                preset=kw.get("preset", "claude"),
            ),
        )
    except ImportError as e:
        logger.warning(f"Claude engine not available: {e}")
