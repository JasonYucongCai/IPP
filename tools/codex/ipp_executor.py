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
tools/codex/ipp_executor.py — Codex Legacy Toolset IPP v0.2.8 Executor
                          (scoped execution)

First-class IPP node (tools.codex):

  tools/codex/ipp.json ──► Γ ──► this Ξ (guardrail envelope)
       (toolset port,           │
        legacy process)         └── binds H → TOOL_MAP (19 flat tools)

Operations (input port): list_tools, tool_defs, tool_info, execute,
catalog, count. Out-of-scope tools raise → the envelope's ε routes them
through the fallback chain (tools.copilot, §7.5.6).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from ipp.api import (ExecutionContext, ExecutionResult, IPPDefinition,
                     IPPExecutor, get_registry)
from ipp.schema import load_definition_file

logger = logging.getLogger("tools.codex.ipp")

NODE_ID = "tools.codex"
ENGINE_ID = "codex"
DEFAULT_PRESET = ""
_JSON_PATH = Path(__file__).resolve().parent / "ipp.json"


def _toolset_names(preset: str = DEFAULT_PRESET) -> set[str]:
    """The tool names in this toolset (Codex: legacy flat tools)."""
    from tools.codex import TOOL_MAP
    return set(TOOL_MAP.keys())


# ══════════════════════════════════════════════════════════════════════════════
# Handler — the Codex legacy toolset process realization (H of tools.codex)
# ══════════════════════════════════════════════════════════════════════════════

def _handler(payload: dict[str, Any], context: ExecutionContext) -> Any:
    """Execute a toolset operation under the IPP guardrail."""
    operation = (payload or {}).get("operation", "")
    data = (payload or {}).get("data", {}) or {}
    preset = data.get("preset", DEFAULT_PRESET)
    allowed = _toolset_names(preset)

    if operation in ("list_entries", "read_text", "write_text"):
        from config import Config
        from tools.codex.tools import tool_write_file
        root = Config.WORKSPACE_ROOT.resolve()
        relative = data.get("path", "")
        if not isinstance(relative, str):
            raise ValueError("Invalid workspace path")
        path = (root / relative).resolve()
        if not path.is_relative_to(root) or any(part.startswith(".") for part in path.relative_to(root).parts):
            raise ValueError("Path is outside the visible workspace")
        if operation == "list_entries":
            if not path.is_dir():
                raise ValueError("Not a directory")
            entries = []
            for entry in sorted(path.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower())):
                if entry.name.startswith(".") or not entry.resolve().is_relative_to(root):
                    continue
                entries.append({"name": entry.name,
                                "path": entry.relative_to(root).as_posix(),
                                "is_dir": entry.is_dir()})
            return {"path": path.relative_to(root).as_posix() if path != root else "",
                    "entries": entries}
        if not path.is_file() or path.stat().st_size > 1_000_000:
            raise ValueError("File is missing or too large for the editor")
        if operation == "read_text":
            return {"path": path.relative_to(root).as_posix(),
                    "content": path.read_text(encoding="utf-8")}
        content = data.get("content")
        if not isinstance(content, str) or len(content.encode("utf-8")) > 1_000_000:
            raise ValueError("Invalid file content")
        result = tool_write_file(str(path), content)
        if result.startswith("[ERROR]"):
            raise ValueError("Could not save file")
        return {"path": path.relative_to(root).as_posix(), "saved": True}

    if operation == "list_tools":
        return {"engine_id": ENGINE_ID, "preset": preset,
                "tools": sorted(allowed), "count": len(allowed)}

    if operation == "tool_defs":
        from tools.codex import TOOLS
        defs = [{"type": "function",
                 "function": {"name": t["function"]["name"],
                              "description": t["function"].get("description", ""),
                              "parameters": t["function"].get("parameters", {})}}
                for t in TOOLS
                if t.get("function", {}).get("name") in allowed]
        return {"engine_id": ENGINE_ID, "preset": preset,
                "tool_defs": defs, "count": len(defs)}

    if operation == "tool_info":
        name = data.get("tool_name", "")
        if name not in allowed:
            raise ValueError(f"tool {name!r} not in {ENGINE_ID} toolset")
        from tools.codex import TOOLS
        for t in TOOLS:
            if t.get("function", {}).get("name") == name:
                return {"tool_info": {"type": "function",
                                      "function": {
                                          "name": t["function"]["name"],
                                          "description": t["function"].get("description", ""),
                                          "parameters": t["function"].get("parameters", {})}}}
        raise ValueError(f"unknown tool: {name!r}")

    if operation == "execute":
        name = data.get("tool_name", "")
        if name not in allowed:
            raise ValueError(f"tool {name!r} not in {ENGINE_ID} toolset")
        from tools.codex import execute_tool
        result = execute_tool(name, data.get("arguments", {}) or {})
        return {"tool_name": name, "result": str(result)}

    if operation == "catalog":
        return {"catalog": {"total": len(allowed),
                            "engine": ENGINE_ID,
                            "preset": preset,
                            "tools": sorted(allowed)}}

    if operation == "count":
        return {"engine_id": ENGINE_ID, "count": len(allowed)}

    raise ValueError(f"unknown toolset operation: {operation!r}")


# ══════════════════════════════════════════════════════════════════════════════
# IPP v0.2.8 surface
# ══════════════════════════════════════════════════════════════════════════════

def ipp_definition() -> IPPDefinition:
    """Load the declarative IPP Json File for this folder (F)."""
    return load_definition_file(_JSON_PATH)


def get_ipp_executor() -> IPPExecutor:
    """The folder's constructed IPP Executor (Ξ)."""
    from tools.codex.ipp_object import get_ipp_object
    return get_ipp_object().executor


def ipp_executor() -> IPPExecutor:
    """Register + return the tools.codex executor (compat name)."""
    register_ipp()
    return get_ipp_executor()


def execute_ipp(payload: dict[str, Any],
                context: Optional[ExecutionContext] = None) -> ExecutionResult:
    """Execute a toolset operation through the full guardrail envelope."""
    register_ipp()
    return get_registry().execute(NODE_ID, payload, context)


def register_ipp() -> str:
    """Register the tools.codex node in the decentralized registry."""
    get_registry().register_folder(_JSON_PATH.parent)
    return NODE_ID
