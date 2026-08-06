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
ui/ipp_executor.py — Web Interface IPP v0.2.8 Executor + public surface

This module IS the single public surface of the ui folder (the actual
Flask app lives in ui/web_server.py).

  IPP Json File (ui/ipp.json) ──► Γ ──► this Ξ (guardrail envelope)

The handler dispatches UI operations (server lifecycle, template/route
introspection, version).
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Optional

from ipp.api import (ExecutionContext, ExecutionResult, IPPDefinition,
                     IPPExecutor, get_registry)
from ipp.schema import load_definition_file

logger = logging.getLogger("ui.ipp")

NODE_ID = "ui.web"
_JSON_PATH = Path(__file__).resolve().parent / "ipp.json"

# Server lifecycle state (Σ_Ξ of ui.web — disjoint from Ω's state)
_server_running = False
_server_host = ""
_server_port = 0
_server_thread: Optional[threading.Thread] = None


# ══════════════════════════════════════════════════════════════════════════════
# Handler — the interface process realization (H of ui.web)
# ══════════════════════════════════════════════════════════════════════════════

def _handler(payload: dict[str, Any], context: ExecutionContext) -> Any:
    """Dispatch a UI operation to the web server layer."""
    global _server_running, _server_host, _server_port
    operation = (payload or {}).get("operation", "")
    data = (payload or {}).get("data", {}) or {}

    if operation == "start_server":
        host = data.get("host", "127.0.0.1")
        port = int(data.get("port", 5050))
        debug = bool(data.get("debug", False))
        _server_running = True
        _server_host = host
        _server_port = port
        return {
            "started": True,
            "host": host,
            "port": port,
            "debug": debug,
            "url": f"http://{host}:{port}",
            "note": "launch via ui.web_server.start_web() (blocking Flask server)",
        }

    if operation == "stop_server":
        _server_running = False
        return {"stopped": True}

    if operation == "server_status":
        return {
            "running": _server_running,
            "host": _server_host,
            "port": _server_port,
            "thread_alive": bool(_server_thread and _server_thread.is_alive()),
        }

    if operation == "templates":
        from ui.web_server import app
        templates_dir = Path(__file__).resolve().parent / "templates"
        files = sorted(p.name for p in templates_dir.iterdir()
                       if p.is_file()) if templates_dir.is_dir() else []
        return {"templates": files, "template_folder": str(templates_dir)}

    if operation == "route_map":
        from ui.web_server import app
        routes = sorted(f"{r.rule} [{','.join(sorted(r.methods or []))}]"
                        for r in app.url_map.iter_rules())
        return {"routes": routes, "count": len(routes)}

    if operation == "version":
        import ipp
        from config import Config
        return {
            "ipp_version": ipp.__version__,
            "platform": "Codex Local (IPP v0.2.8)",
            "model": Config.get_model(),
            "node_id": NODE_ID,
        }

    raise ValueError(f"unknown UI operation: {operation!r}")


# ══════════════════════════════════════════════════════════════════════════════
# IPP v0.2.8 surface
# ══════════════════════════════════════════════════════════════════════════════

def ipp_definition() -> IPPDefinition:
    """Load the declarative IPP Json File for this folder (F)."""
    return load_definition_file(_JSON_PATH)


def get_ipp_executor() -> IPPExecutor:
    """The folder's constructed IPP Executor (Ξ)."""
    from ui.ipp_object import get_ipp_object
    return get_ipp_object().executor


def ipp_executor() -> IPPExecutor:
    """Register + return the ui.web executor (compat name)."""
    register_ipp()
    return get_ipp_executor()


def execute_ipp(payload: dict[str, Any],
                context: Optional[ExecutionContext] = None) -> ExecutionResult:
    """Execute a UI operation through the full guardrail envelope."""
    register_ipp()
    return get_registry().execute(NODE_ID, payload, context)


def register_ipp() -> str:
    """Register the ui.web node in the decentralized registry."""
    get_registry().register_folder(_JSON_PATH.parent)
    return NODE_ID
