"""
agents/api.py — ACP (Agent Communication Protocol) — IPP Decentralized Dispatch

IPP Architecture:
  Every engine is an IPP. The ACP layer provides:
    1. Discovery — query which engines exist and their capabilities
    2. Resolution — engine_id + mode + preset -> concrete engine instance
    3. Lifecycle — create, reset, destroy per session
    4. Interop — engines calling other engines (ACP bridge)

Protocol stack:
  ACP (this)     — Agent Communication Protocol
  MCP (tools/)   — Model Context Protocol
  KGP (kg/)      — Knowledge Graph Protocol
  RP  (ref/)     — Reference Protocol
"""

from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger("codex.agents.api")

# Core registry
from agents.registry import EngineRegistry, EngineInfo, get_engine_registry
from agents.codex import ToolCallEvent, ApprovalDecision, TurnContext

# Engine defaults — each engine's factory kwargs when no preset specified
ENGINE_DEFAULTS = {
    "copilot": {"mode": "agent", "autopilot": False},
    "codex":   {"mode": "agent"},
    "grok":    {"mode": "agent", "preset": "grok-build"},
    "claude":  {"mode": "agent", "preset": "claude-full"},
}


def resolve_engine(engine_id="", mode="", preset="", autopilot=False,
                   model="", workspace_root="", **extra):
    """IPP Resolver — the single function that creates ALL engines.

    Merges ENGINE_DEFAULTS with caller args. Passes preset so each engine
    gets the correct toolset from its own definition module.
    """
    defaults = dict(ENGINE_DEFAULTS.get(engine_id, {}))
    if mode: defaults["mode"] = mode
    if preset: defaults["preset"] = preset
    if autopilot: defaults["autopilot"] = True
    if model: defaults["model"] = model
    if workspace_root: defaults["workspace_root"] = workspace_root
    defaults.update(extra)
    return get_engine_registry().create(engine_id=engine_id, **defaults)


def list_engines() -> list[dict]:
    reg = get_engine_registry()
    result = []
    for info in reg.list_enabled():
        e = info.to_api_dict()
        if info.id in ENGINE_DEFAULTS:
            e["default_preset"] = ENGINE_DEFAULTS[info.id].get("preset", "")
        result.append(e)
    return result


def get_engine_info(engine_id: str) -> Optional[dict]:
    info = get_engine_registry().get(engine_id)
    if not info: return None
    e = info.to_api_dict()
    if engine_id in ENGINE_DEFAULTS:
        e["default_preset"] = ENGINE_DEFAULTS[engine_id].get("preset", "")
    return e


def get_default_engine_id() -> str:
    return get_engine_registry().default_id


# Legacy
from agents.codex.engine import CodexEngine as CodexEngineLegacy
from agents.copilot.engine import CodexEngine as CodexEngineEnhanced
CodexEngine = CodexEngineEnhanced


def create_engine(engine_id="", mode="agent", autopilot=False, **kwargs):
    """Legacy factory. Prefer resolve_engine() for new code."""
    return resolve_engine(engine_id=engine_id, mode=mode, autopilot=autopilot, **kwargs)


__all__ = [
    "EngineRegistry", "EngineInfo", "get_engine_registry",
    "resolve_engine", "ENGINE_DEFAULTS",
    "list_engines", "get_engine_info", "get_default_engine_id",
    "CodexEngine", "create_engine",
    "CodexEngineLegacy", "CodexEngineEnhanced",
    "ToolCallEvent", "ApprovalDecision", "TurnContext",
]
