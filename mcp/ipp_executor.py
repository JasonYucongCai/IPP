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
mcp/ipp_executor.py — MCP Client IPP v0.2.8 Executor + public surface

This module IS the single public surface of the mcp folder. The
implementations live in mcp/client.py and mcp/discovery.py.

  IPP Json File (mcp/ipp.json) ──► Γ ──► this Ξ (guardrail envelope)

The handler dispatches MCP server operations:
  • connect          — launch an external MCP server, discover its tools,
                       register them into the unified tool registry
  • disconnect       — terminate a server and remove its tools
  • list             — discover configured servers (workspace configs)
  • register_manual  — register a server definition manually
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from ipp.api import (ExecutionContext, ExecutionResult, IPPDefinition,
                     IPPExecutor, get_registry)
from ipp.schema import load_definition_file

from mcp.client import MCPClient
from mcp.discovery import McpDiscovery, McpServerDefinition

logger = logging.getLogger("mcp.ipp")

NODE_ID = "mcp.client"
_JSON_PATH = Path(__file__).resolve().parent / "ipp.json"


# ══════════════════════════════════════════════════════════════════════════════
# Handler — the external-tool-bridge process realization (H of mcp.client)
# ══════════════════════════════════════════════════════════════════════════════

def _handler(payload: dict[str, Any], context: ExecutionContext) -> Any:
    """Dispatch an MCP server operation."""
    operation = (payload or {}).get("operation", "")
    data = (payload or {}).get("data", {}) or {}

    if operation == "connect":
        name = data.get("name", "")
        command = data.get("command", "")
        env = data.get("env") or {}
        engine_id = data.get("engine_id", "") or "copilot"
        # Resolve an engine to receive the registered MCP tools
        from agents import resolve_engine
        engine = resolve_engine(engine_id=engine_id)
        result = MCPClient.connect_and_register(engine, name, command, env)
        return {"server": name, **result}

    if operation == "disconnect":
        name = data.get("name", "")
        engine_id = data.get("engine_id", "") or "copilot"
        from agents import resolve_engine
        engine = resolve_engine(engine_id=engine_id)
        result = MCPClient.disconnect(engine, name)
        return {"server": name, **result}

    if operation == "list":
        workspace_root = data.get("workspace_root", "")
        discovery = McpDiscovery(workspace_root=workspace_root)
        servers = discovery.discover()
        return {"servers": [
            {"name": s.name, "command": s.command, "args": s.args,
             "auto_start": s.auto_start, "source": s.source}
            for s in servers]}

    if operation == "register_manual":
        workspace_root = data.get("workspace_root", "")
        discovery = McpDiscovery(workspace_root=workspace_root)
        discovery.register_manual(
            name=data.get("name", ""),
            command=data.get("command", ""),
            args=data.get("args"),
            env=data.get("env"),
            auto_start=bool(data.get("auto_start", False)),
        )
        return {"registered": True, "name": data.get("name", "")}

    raise ValueError(f"unknown MCP client operation: {operation!r}")


# ══════════════════════════════════════════════════════════════════════════════
# IPP v0.2.8 surface
# ══════════════════════════════════════════════════════════════════════════════

def ipp_definition() -> IPPDefinition:
    """Load the declarative IPP Json File for this folder (F)."""
    return load_definition_file(_JSON_PATH)


def get_ipp_executor() -> IPPExecutor:
    """The folder's constructed IPP Executor (Ξ)."""
    from mcp.ipp_object import get_ipp_object
    return get_ipp_object().executor


def ipp_executor() -> IPPExecutor:
    """Register + return the mcp.client executor (compat name)."""
    register_ipp()
    return get_ipp_executor()


def execute_ipp(payload: dict[str, Any],
                context: Optional[ExecutionContext] = None) -> ExecutionResult:
    """Execute an MCP operation through the full guardrail envelope."""
    register_ipp()
    return get_registry().execute(NODE_ID, payload, context)


def register_ipp() -> str:
    """Register the mcp.client node in the decentralized registry."""
    get_registry().register_folder(_JSON_PATH.parent)
    return NODE_ID
