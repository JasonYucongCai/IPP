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
agents/ipp_executor.py — ACP (Agent Communication Protocol) IPP v0.2.8
                    Router — the public surface of the agents folder

This module IS the single public surface of the agents folder. It
provides:

  1. The agents.acp ROUTER node (Ξ) — routes every engine operation to
     the four real engine IPP nodes:

        agents.claude  ── ClaudeEngine   (real execution)
        agents.codex   ── CodexEngine    (real execution)
        agents.copilot ── CopilotEngine  (real execution)
        agents.grok    ── GrokEngine     (real execution)

     Each routed hop is itself guarded and audited — a routed chat turn
     produces a routing record (agents.acp) + an execution record
     (agents.{engine_id}) — a complete chain of custody (§7.5.3).

  2. The routing facade (resolve_engine, list_engines, ...) — every
     facade call passes through the agents.acp guardrail envelope
     (ι → π → Ω → ι → ρ → τ, Invariant I2 — no bypass).

The four engine nodes own their engines: construction is routed to
each folder's ipp_executor module (engine_instance).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from ipp.api import (ExecutionContext, ExecutionResult, IPPDefinition,
                     IPPExecutor, get_registry)
from ipp.schema import load_definition_file

logger = logging.getLogger("agents.ipp")

NODE_ID = "agents.acp"
_JSON_PATH = Path(__file__).resolve().parent / "ipp.json"

# ── Engine routing tables ───────────────────────────────────────────────────

# Engine defaults — routing kwargs for each engine access point
ENGINE_DEFAULTS = {
    "copilot": {"mode": "agent", "autopilot": False},
    "codex":   {"mode": "agent"},
    "grok":    {"mode": "agent", "preset": "grok-build"},
    "claude":  {"mode": "agent", "preset": "claude-full"},
}

# Engine access point → engine folder executor module
ENGINE_EXECUTOR_MODULES = {
    "copilot": "agents.copilot.ipp_executor",
    "codex": "agents.codex.ipp_executor",
    "grok": "agents.grok.ipp_executor",
    "claude": "agents.claude.ipp_executor",
}

# The four real engine nodes — the 4 access points / 4 ports of the ACP
ENGINE_NODES = {
    "copilot": "agents.copilot",
    "codex": "agents.codex",
    "grok": "agents.grok",
    "claude": "agents.claude",
}

ROUTED_OPERATIONS = ("resolve", "chat", "chat_stream", "reset",
                     "switch_mode", "list_tools", "engine_info")


def _resolve_engine_id(engine_id: str) -> str:
    """Resolve an empty engine_id to the default engine."""
    if engine_id in ENGINE_EXECUTOR_MODULES:
        return engine_id
    from agents.registry import get_engine_registry
    return get_engine_registry().default_id


def _load_executor_module(engine_id: str):
    """Load the engine folder executor module (routing target)."""
    mod_name = ENGINE_EXECUTOR_MODULES.get(engine_id, "")
    if not mod_name:
        raise ValueError(f"unknown engine: {engine_id!r} — "
                         f"available: {sorted(ENGINE_EXECUTOR_MODULES)}")
    return __import__(mod_name, fromlist=["engine_instance"])


def resolve_engine(engine_id="", mode="", preset="", autopilot=False,
                   model="", workspace_root="", session_id="", **extra):
    """IPP router — the single function that creates ALL engines.

    Merges ENGINE_DEFAULTS with caller args, then routes construction
    to the engine's folder IPP executor (engine_instance). The engine
    folder owns construction; this function is pure routing.
    """
    engine_id = _resolve_engine_id(engine_id)
    defaults = dict(ENGINE_DEFAULTS.get(engine_id, {}))
    if mode: defaults["mode"] = mode
    if preset: defaults["preset"] = preset
    if autopilot: defaults["autopilot"] = True
    if model: defaults["model"] = model
    if workspace_root: defaults["workspace_root"] = workspace_root
    if session_id: defaults["session_id"] = session_id
    defaults.update(extra)
    module = _load_executor_module(engine_id)
    return module.engine_instance(**defaults)


def create_engine(engine_id="", mode="agent", autopilot=False, **kwargs):
    """Legacy factory (routing). Prefer resolve_engine() for new code."""
    return resolve_engine(engine_id=engine_id, mode=mode, autopilot=autopilot,
                          **kwargs)


# ══════════════════════════════════════════════════════════════════════════════
# Handler — the ACP router process realization (H of agents.acp)
# ══════════════════════════════════════════════════════════════════════════════

def _route(engine_id: str, payload: dict[str, Any],
           context: Optional[ExecutionContext]) -> Any:
    """Route an engine operation to the engine's IPP executor node."""
    node = ENGINE_NODES.get(engine_id, "")
    if not node:
        raise ValueError(f"unknown engine: {engine_id!r} — "
                         f"available: {sorted(ENGINE_NODES)}")
    result = get_registry().execute(node, payload, context)
    return result.output


def _handler(payload: dict[str, Any], context: ExecutionContext) -> Any:
    """Dispatch an ACP operation — pure routing to the engine nodes."""
    operation = (payload or {}).get("operation", "")
    data = (payload or {}).get("data", {}) or {}
    engine_id = data.get("engine_id", "")

    if operation == "list_engines":
        # Aggregate engine_info from the four engine nodes (the 4 ports)
        engines = []
        for eid, node in ENGINE_NODES.items():
            try:
                r = get_registry().execute(
                    node, {"operation": "engine_info", "data": {}}, context)
                engines.append(r.output["engine_info"])
            except Exception as e:  # pragma: no cover
                logger.warning("engine_info for %s failed: %s", eid, e)
        return {"engines": engines}

    if operation == "default_engine":
        from agents.registry import get_engine_registry
        return {"default_engine": get_engine_registry().default_id}

    if operation in ROUTED_OPERATIONS:
        if not engine_id:
            from agents.registry import get_engine_registry
            engine_id = get_engine_registry().default_id
        return _route(engine_id, payload, context)

    raise ValueError(f"unknown ACP operation: {operation!r}")


# ══════════════════════════════════════════════════════════════════════════════
# Routing facade — every call passes through the agents.acp envelope
# ══════════════════════════════════════════════════════════════════════════════

def _acp_route(payload: dict) -> dict:
    """Route an ACP discovery/operation through the agents.acp executor."""
    result = execute_ipp(payload)
    return result.output


def list_engines() -> list[dict]:
    """Discover engines — routed through the agents.acp executor, which
    aggregates engine_info from the four engine IPP nodes."""
    return _acp_route({"operation": "list_engines"}).get("engines", [])


def get_engine_info(engine_id: str) -> Optional[dict]:
    """Engine metadata — routed to the engine's IPP node via agents.acp."""
    engine_id = _resolve_engine_id(engine_id)
    out = _acp_route({"operation": "engine_info",
                      "data": {"engine_id": engine_id}})
    return out.get("engine_info")


def get_default_engine_id() -> str:
    from agents.registry import get_engine_registry
    return get_engine_registry().default_id


# ══════════════════════════════════════════════════════════════════════════════
# IPP v0.2.8 surface
# ══════════════════════════════════════════════════════════════════════════════

def ipp_definition() -> IPPDefinition:
    """Load the declarative IPP Json File for this folder (F)."""
    return load_definition_file(_JSON_PATH)


def get_ipp_executor() -> IPPExecutor:
    """The folder's constructed IPP Executor (Ξ) — the ACP router."""
    from agents.ipp_object import get_ipp_object
    return get_ipp_object().executor


def ipp_executor() -> IPPExecutor:
    """Register + return the agents.acp executor (v0.2.2 compat name)."""
    register_ipp()
    return get_ipp_executor()


def execute_ipp(payload: dict[str, Any],
                context: Optional[ExecutionContext] = None) -> ExecutionResult:
    """Execute an ACP operation through the full guardrail envelope."""
    register_ipp()
    return get_registry().execute(NODE_ID, payload, context)


def register_ipp() -> str:
    """Register the agents.acp node in the decentralized registry."""
    get_registry().register_folder(_JSON_PATH.parent)
    return NODE_ID
