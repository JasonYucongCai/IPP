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
reference/ipp_executor.py — Reference Protocol (RP) IPP v0.2.8 Executor
                       + public surface

This module IS the single public surface of the reference folder.
The implementation lives in reference/manager.py.

  IPP Json File (reference/ipp.json) ──► Γ ──► this Ξ (guardrail envelope)

The handler dispatches RP operations (ArXiv search/fetch/download,
paper management, tagging, notes, export, stats, persistence).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from ipp.api import (ExecutionContext, ExecutionResult, IPPDefinition,
                     IPPExecutor, get_registry)
from ipp.schema import load_definition_file

from reference.manager import Paper, ReferenceManager, get_reference_manager

logger = logging.getLogger("reference.ipp")

NODE_ID = "reference.rp"
_JSON_PATH = Path(__file__).resolve().parent / "ipp.json"


# ══════════════════════════════════════════════════════════════════════════════
# Handler — the RP process realization (H of reference.rp)
# ══════════════════════════════════════════════════════════════════════════════

def _handler(payload: dict[str, Any], context: ExecutionContext) -> Any:
    """Dispatch an RP operation to the ReferenceManager."""
    ref = get_reference_manager()
    operation = (payload or {}).get("operation", "")
    data = (payload or {}).get("data", {}) or {}

    if operation == "search_arxiv":
        papers = ref.search_arxiv(data.get("query", ""),
                                  max_results=data.get("max_results", 10))
        return {"papers": [p.to_dict() for p in papers]}

    if operation == "fetch_paper":
        paper = ref.fetch_paper(data.get("arxiv_id", ""))
        return {"paper": paper.to_dict() if paper else None}

    if operation == "download_paper":
        result = ref.download_paper(data.get("arxiv_id", ""))
        return {"result": result}

    if operation == "list_papers":
        papers = ref.list_papers(category=data.get("category"),
                                 tag=data.get("tag"))
        return {"papers": [p.to_dict() for p in papers]}

    if operation == "get_paper":
        paper = ref.get_paper(data.get("arxiv_id", ""))
        return {"paper": paper.to_dict() if paper else None}

    if operation == "search_papers":
        papers = ref.search_papers(data.get("query", ""))
        return {"papers": [p.to_dict() for p in papers]}

    if operation == "add_paper_notes":
        result = ref.add_paper_notes(data.get("arxiv_id", ""),
                                     data.get("notes", ""))
        return {"result": result}

    if operation == "tag_paper":
        result = ref.tag_paper(data.get("arxiv_id", ""),
                               data.get("tag", ""))
        return {"result": result}

    if operation == "export_json":
        return {"export": ref.export_json()}

    if operation == "export_bibtex":
        return {"bibtex": ref.export_bibtex(data.get("arxiv_ids") or [])}

    if operation == "stats":
        return {"stats": ref.stats()}

    if operation == "save":
        ref.save()
        return {"saved": True}

    raise ValueError(f"unknown RP operation: {operation!r}")


# ══════════════════════════════════════════════════════════════════════════════
# IPP v0.2.8 surface
# ══════════════════════════════════════════════════════════════════════════════

def ipp_definition() -> IPPDefinition:
    """Load the declarative IPP Json File for this folder (F)."""
    return load_definition_file(_JSON_PATH)


def get_ipp_executor() -> IPPExecutor:
    """The folder's constructed IPP Executor (Ξ)."""
    from reference.ipp_object import get_ipp_object
    return get_ipp_object().executor


def ipp_executor() -> IPPExecutor:
    """Register + return the reference.rp executor (compat name)."""
    register_ipp()
    return get_ipp_executor()


def execute_ipp(payload: dict[str, Any],
                context: Optional[ExecutionContext] = None) -> ExecutionResult:
    """Execute an RP operation through the full guardrail envelope."""
    register_ipp()
    return get_registry().execute(NODE_ID, payload, context)


def register_ipp() -> str:
    """Register the reference.rp node in the decentralized registry."""
    get_registry().register_folder(_JSON_PATH.parent)
    return NODE_ID
