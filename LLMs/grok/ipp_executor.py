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
LLMs/grok/ipp_executor.py — Grok Provider IPP v0.2.8 Executor
                       (real execution)

First-class IPP node (llms.grok):

  LLMs/grok/ipp.json ──► Γ ──► this Ξ (guardrail envelope)
       (provider port,            │
        grok process)             └── binds H → GrokProvider

Operations (input port): provider_info, list_models, create_completion,
create_completion_stream, switch_model.

Provider construction is owned by this folder: `provider_instance()`
builds the GrokProvider; llms.api routes to it.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from ipp.api import (ExecutionContext, ExecutionResult, IPPDefinition,
                     IPPExecutor, get_registry)
from ipp.schema import load_definition_file

logger = logging.getLogger("llms.grok.ipp")

NODE_ID = "llms.grok"
PROVIDER_ID = "grok"
_JSON_PATH = Path(__file__).resolve().parent / "ipp.json"


def provider_instance(model: str = "", **kwargs) -> Any:
    """Provider construction — owned by this folder executor."""
    from LLMs.grok.provider import GrokProvider
    return GrokProvider(model=model or None)


def _provider_info(provider: Any) -> dict:
    """Introspection for llms.grok."""
    from LLMs.grok.provider import GrokProvider
    return {
        "id": PROVIDER_ID,
        "name": "Grok (xAI)",
        "description": "xAI Grok API (OpenAI-compatible endpoint)",
        "model": getattr(provider, "model", GrokProvider.DEFAULT_MODEL),
        "available": bool(getattr(provider, "is_available", True)),
        "models": list(getattr(GrokProvider, "AVAILABLE_MODELS", [])),
    }


def _serialize_completion(result: Any) -> dict:
    """Serialize an OpenAI-compatible completion result (defensive)."""
    choice = getattr(result, "choices", None) or []
    message = getattr(choice[0], "message", None) if choice else None
    usage = getattr(result, "usage", None)
    return {
        "content": getattr(message, "content", None) if message else None,
        "tool_calls": (getattr(message, "tool_calls", None)
                       if message else None),
        "usage": ({"total_tokens": getattr(usage, "total_tokens", None)}
                  if usage is not None else None),
        "model": getattr(result, "model", ""),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Handler — the Grok provider process realization (H of llms.grok)
# ══════════════════════════════════════════════════════════════════════════════

def _handler(payload: dict[str, Any], context: ExecutionContext) -> Any:
    """Execute a Grok provider operation under the IPP guardrail."""
    operation = (payload or {}).get("operation", "")
    data = (payload or {}).get("data", {}) or {}
    provider = provider_instance(model=data.get("model", ""))

    if operation == "provider_info":
        return {"provider_info": _provider_info(provider)}

    if operation == "list_models":
        return {"provider_id": PROVIDER_ID,
                "models": _provider_info(provider)["models"]}

    if operation == "create_completion":
        if not getattr(provider, "is_available", True):
            raise RuntimeError("Grok provider unavailable — no GROK_API_KEY")
        result = provider.create_completion(
            messages=data.get("messages", []) or [],
            tools=data.get("tools"),
            temperature=float(data.get("temperature", 0.3)),
            max_tokens=int(data.get("max_tokens", 4096)),
        )
        return {"provider_id": PROVIDER_ID,
                "completion": _serialize_completion(result)}

    if operation == "create_completion_stream":
        events = []
        content_parts = []
        usage_total = 0
        result = None
        gen = provider.create_completion_stream(
            messages=data.get("messages", []) or [],
            tools=data.get("tools"),
            temperature=float(data.get("temperature", 0.3)),
            max_tokens=int(data.get("max_tokens", 4096)),
        )
        try:
            while True:
                kind, chunk = next(gen)
                if kind == "text":
                    content_parts.append(chunk)
                elif kind == "usage":
                    usage_total = chunk
                events.append({"kind": kind, "data": chunk})
        except StopIteration as e:
            result = e.value
        return {"provider_id": PROVIDER_ID,
                "events": events,
                "content": "".join(content_parts),
                "usage": {"total_tokens": usage_total},
                "completion": _serialize_completion(result)
                if result is not None else None}

    if operation == "switch_model":
        provider.switch_model(data.get("model", ""))
        return {"provider_id": PROVIDER_ID,
                "model": getattr(provider, "model", "")}

    raise ValueError(f"unknown provider operation: {operation!r}")


# ══════════════════════════════════════════════════════════════════════════════
# IPP v0.2.8 surface
# ══════════════════════════════════════════════════════════════════════════════

def ipp_definition() -> IPPDefinition:
    """Load the declarative IPP Json File for this folder (F)."""
    return load_definition_file(_JSON_PATH)


def get_ipp_executor() -> IPPExecutor:
    """The folder's constructed IPP Executor (Ξ)."""
    from LLMs.grok.ipp_object import get_ipp_object
    return get_ipp_object().executor


def ipp_executor() -> IPPExecutor:
    """Register + return the llms.grok executor (compat name)."""
    register_ipp()
    return get_ipp_executor()


def execute_ipp(payload: dict[str, Any],
                context: Optional[ExecutionContext] = None) -> ExecutionResult:
    """Execute a provider operation through the full guardrail envelope."""
    register_ipp()
    return get_registry().execute(NODE_ID, payload, context)


def register_ipp() -> str:
    """Register the llms.grok node in the decentralized registry."""
    get_registry().register_folder(_JSON_PATH.parent)
    return NODE_ID
