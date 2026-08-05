# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
reference/ipp_executor.py — Reference Protocol (RP) IPP v0.2.3 Executor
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
# IPP v0.2.3 surface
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
