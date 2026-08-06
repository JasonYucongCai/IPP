# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.

# ═══════════════════════════════════════════════════════════════════════════
# IPP v0.2.8 — THIS FILE REALIZES Ξ (the Executor) + H OF ONE NODE
# ═══════════════════════════════════════════════════════════════════════════
# Pipeline:  F (this folder's ipp.json) × 𝒢 ──► Γ (ipp/constructor.py)
#            ──► (Ω_k, Ξ_k) per channel — this module owns the Ξ side
#            AND the handler H that the Object binds.
#
# This is the folder's PUBLIC IPP SURFACE — the uniform 5-function
# contract every folder exposes (the platform's decentralized entry
# points, spec §7.3):
#     ipp_definition()  → F (the folder's IPP Json File)
#     get_ipp_executor()/ipp_executor() → the constructed Ξ (guardrail
#         envelope: ι_pre → π → [Ω.run] → ι_post → ρ → τ*_dispatch)
#     execute_ipp(payload) → guarded execution through that envelope
#     register_ipp()    → register this node in the decentralized
#         registry (graph context 𝒢, §3.2)
#
# The Executor owns the ENFORCEMENT layers of the ten-layer taxonomy
# (spec §7.1, Theorem 3): Λ5 Integrity (ξ_decl.integrity), Λ7 Policy,
# Λ8 Provenance, Λ9 Error, Λ10 Edge/Topology (external K_τ + internal
# topology). The COMPUTATION layers (Λ1–Λ4, Λ6) live in the sibling
# ipp_object.py.
#
# The handler H defined here (`_handler`) is the node's core
# transformation — a pure routing function (routers), a real engine
# driver (agents.*), a provider driver (llms.*), etc. It runs INSIDE
# the envelope only (Invariant I2 — no bypass).
# ═══════════════════════════════════════════════════════════════════════════
"""
agents/claude/ipp_executor.py — Claude Engine IPP v0.2.8 Executor (real execution)

This executor IS the execution of the Claude engine under the IPP
protocol. First-class IPP node (agents.claude) with the SAME Port
contract as the other three engine nodes:

  agents/claude/ipp.json ──► Γ ──► this Ξ (guardrail envelope)
       (same port,                 │
        claude process)            └── binds H → agents.claude.engine

Operations (input port): resolve, chat, chat_stream, engine_info,
reset, switch_mode, list_tools.

Engine construction is owned by this folder: `engine_instance()` builds
the Claude engine via its own factory (preset-aware); agents.acp routes
to it.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from ipp.api import (ExecutionContext, ExecutionResult, IPPDefinition,
                     IPPExecutor, get_registry)
from ipp.schema import load_definition_file

logger = logging.getLogger("agents.claude.ipp")

NODE_ID = "agents.claude"
ENGINE_ID = "claude"
DEFAULT_PRESET = "claude-full"
_JSON_PATH = Path(__file__).resolve().parent / "ipp.json"

# Per-session engine cache (session_id → engine)
_ENGINES: dict[str, Any] = {}


def _build_engine(mode: str = "agent", preset: str = DEFAULT_PRESET,
                  autopilot: bool = False, model: str = "",
                  workspace_root: str = "") -> Any:
    """Construct the Claude engine through its own factory (preset-aware)."""
    from agents.claude.engine import create_engine
    return create_engine(mode=mode, autopilot=autopilot, preset=preset,
                         model=model, workspace_root=workspace_root)


def engine_instance(mode: str = "agent", preset: str = DEFAULT_PRESET,
                    autopilot: bool = False, model: str = "",
                    workspace_root: str = "", session_id: str = "",
                    **kwargs) -> Any:
    """Engine construction — owned by this folder executor.

    agents.acp (the ACP router) maps resolve_engine() here.
    Session-scoped: the same session reuses its engine (stateful turns).
    """
    if session_id and session_id in _ENGINES:
        return _ENGINES[session_id]
    engine = _build_engine(mode=mode, preset=preset, autopilot=autopilot,
                           model=model, workspace_root=workspace_root)
    if session_id:
        _ENGINES[session_id] = engine
    return engine


def _resolve_session(data: dict, context: Optional[ExecutionContext]) -> str:
    return (data.get("session_id", "") or
            (context.session_id if context else "") or "")


def _event_dict(event: Any) -> dict:
    """Serialize a ToolCallEvent into a JSON-safe dict."""
    if hasattr(event, "to_dict"):
        return event.to_dict()
    return {"type": getattr(event, "type", type(event).__name__),
            "content": getattr(event, "content", None),
            "tool": getattr(event, "tool", None),
            "args": getattr(event, "args", None)}


# ══════════════════════════════════════════════════════════════════════════════
# Handler — the Claude engine process realization (H of agents.claude)
# ══════════════════════════════════════════════════════════════════════════════

def _handler(payload: dict[str, Any], context: ExecutionContext) -> Any:
    """Execute a Claude engine operation under the IPP guardrail."""
    operation = (payload or {}).get("operation", "")
    data = (payload or {}).get("data", {}) or {}
    session_id = _resolve_session(data, context)
    mode = data.get("mode", "agent")
    preset = data.get("preset", DEFAULT_PRESET)
    engine = engine_instance(mode=mode, preset=preset,
                             autopilot=bool(data.get("autopilot", False)),
                             model=data.get("model", ""),
                             workspace_root=data.get("workspace_root", ""),
                             session_id=session_id)

    if operation == "resolve":
        return {"resolved": True, "engine_id": ENGINE_ID,
                "mode": mode, "preset": preset,
                "engine_class": f"{type(engine).__module__}.{type(engine).__name__}"}

    if operation == "chat":
        message = data.get("message", "")
        response = engine.chat(message, verbose=False)
        return {"engine_id": ENGINE_ID, "mode": mode, "preset": preset,
                "response": response}

    if operation == "chat_stream":
        events = []
        final_text = ""
        for event in engine.chat_stream(data.get("message", "")):
            d = _event_dict(event)
            if d.get("type") == "text":
                final_text += (d.get("content") or "")
            events.append(d)
        return {"engine_id": ENGINE_ID, "mode": mode, "preset": preset,
                "events": events, "response": final_text}

    if operation == "engine_info":
        from agents.registry import get_engine_registry
        from agents.ipp_executor import ENGINE_DEFAULTS
        info = get_engine_registry().get(ENGINE_ID)
        if info is None:
            raise ValueError(f"engine {ENGINE_ID!r} not in EngineRegistry")
        result = info.to_api_dict()
        result["default_preset"] = ENGINE_DEFAULTS.get(ENGINE_ID, {}).get("preset", "")
        return {"engine_info": result}

    if operation == "reset":
        reset = getattr(engine, "reset", None)
        if callable(reset):
            reset()
        if session_id in _ENGINES:
            del _ENGINES[session_id]
        return {"reset": True, "engine_id": ENGINE_ID}

    if operation == "switch_mode":
        mode_map = {"ask": "ask", "edit": "edit", "agent": "agent", "plan": "plan"}
        new_mode = mode_map.get(data.get("mode", ""), "")
        if new_mode:
            cur = getattr(engine, "mode", None)
            if cur is not None:
                try:
                    engine.mode = type(cur)(new_mode)
                except Exception:
                    engine.mode = new_mode
            else:
                engine.mode = new_mode
        return {"engine_id": ENGINE_ID,
                "mode": str(getattr(engine, "mode", new_mode))}

    if operation == "list_tools":
        from tools.ipp_executor import get_engine_tools, get_engine_tool_count
        from agents.ipp_executor import ENGINE_DEFAULTS
        preset_name = preset or ENGINE_DEFAULTS.get(ENGINE_ID, {}).get("preset", "")
        return {"engine_id": ENGINE_ID, "preset": preset_name,
                "tools": get_engine_tools(ENGINE_ID, preset_name),
                "count": get_engine_tool_count(ENGINE_ID, preset_name)}

    raise ValueError(f"unknown engine operation: {operation!r}")


# ══════════════════════════════════════════════════════════════════════════════
# IPP v0.2.8 surface
# ══════════════════════════════════════════════════════════════════════════════

def ipp_definition() -> IPPDefinition:
    """Load the declarative IPP Json File for this folder (F)."""
    return load_definition_file(_JSON_PATH)


def get_ipp_executor() -> IPPExecutor:
    """The folder's constructed IPP Executor (Ξ)."""
    from agents.claude.ipp_object import get_ipp_object
    return get_ipp_object().executor


def ipp_executor() -> IPPExecutor:
    """Register + return the agents.claude executor (compat name)."""
    register_ipp()
    return get_ipp_executor()


def execute_ipp(payload: dict[str, Any],
                context: Optional[ExecutionContext] = None) -> ExecutionResult:
    """Execute an engine operation through the full guardrail envelope."""
    register_ipp()
    return get_registry().execute(NODE_ID, payload, context)


def register_ipp() -> str:
    """Register the agents.claude node in the decentralized registry."""
    get_registry().register_folder(_JSON_PATH.parent)
    return NODE_ID
