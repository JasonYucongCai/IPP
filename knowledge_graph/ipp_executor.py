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
knowledge_graph/ipp_executor.py — Knowledge Graph Protocol (KGP)
                           IPP v0.2.8 Executor + public surface

This module IS the single public surface of the knowledge_graph folder.
The implementation lives in knowledge_graph/graph.py.

  IPP Json File (knowledge_graph/ipp.json) ──► Γ ──► this Ξ (guardrail envelope)

The handler dispatches KGP operations (CRUD, traversal, search,
persistence) to the KnowledgeGraphAPI singleton.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from ipp.api import (ExecutionContext, ExecutionResult, IPPDefinition,
                     IPPExecutor, get_registry)
from ipp.schema import load_definition_file

from knowledge_graph.graph import (KGEdge, KGNode, KGQueryResult,
                                   KnowledgeGraphAPI, get_knowledge_graph)

logger = logging.getLogger("knowledge_graph.ipp")

NODE_ID = "knowledge_graph.kgp"
_JSON_PATH = Path(__file__).resolve().parent / "ipp.json"


def _result_dict(result: Any) -> dict[str, Any]:
    """Serialize a KGQueryResult."""
    return {
        "nodes": [n.to_dict() for n in result.nodes],
        "edges": [e.to_dict() for e in result.edges],
        "total_nodes": result.total_nodes,
        "total_edges": result.total_edges,
    }


# ══════════════════════════════════════════════════════════════════════════════
# Handler — the KGP process realization (H of knowledge_graph.kgp)
# ══════════════════════════════════════════════════════════════════════════════

def _handler(payload: dict[str, Any], context: ExecutionContext) -> Any:
    """Dispatch a KGP operation to the KnowledgeGraphAPI."""
    kg = get_knowledge_graph()
    operation = (payload or {}).get("operation", "")
    data = (payload or {}).get("data", {}) or {}

    # ── Node operations ───────────────────────────────────────────────
    if operation == "add_node":
        node = kg.add_node(
            node_id=data.get("id", ""),
            type=data.get("type", ""),
            label=data.get("label", ""),
            properties=data.get("properties", {}),
        )
        return {"node": node.to_dict()}

    if operation == "get_node":
        node = kg.get_node(data.get("id", ""))
        return {"node": node.to_dict() if node else None}

    if operation == "update_node":
        node = kg.update_node(
            node_id=data.get("id", ""),
            label=data.get("label"),
            type=data.get("type"),
            properties=data.get("properties"),
        )
        return {"node": node.to_dict() if node else None}

    if operation == "delete_node":
        return {"deleted": kg.delete_node(data.get("id", ""))}

    if operation == "list_nodes":
        return {"nodes": [n.to_dict() for n in kg.get_all_nodes()]}

    if operation == "get_nodes_by_type":
        return {"nodes": [n.to_dict()
                          for n in kg.get_nodes_by_type(data.get("type", ""))]}

    # ── Edge operations ───────────────────────────────────────────────
    if operation == "add_edge":
        edge = kg.add_edge(
            source_id=data.get("source_id", ""),
            target_id=data.get("target_id", ""),
            relation=data.get("relation", ""),
            properties=data.get("properties", {}),
            edge_id=data.get("edge_id"),
        )
        return {"edge": edge.to_dict() if edge else None}

    if operation == "get_edges":
        return {"edges": [e.to_dict()
                          for e in kg.get_edges(data.get("node_id", ""))]}

    if operation == "get_edges_by_relation":
        return {"edges": [e.to_dict()
                          for e in kg.get_edges_by_relation(
                              data.get("relation", ""))]}

    if operation == "delete_edge":
        return {"deleted": kg.delete_edge(data.get("edge_id", ""))}

    # ── Query & traversal ─────────────────────────────────────────────
    if operation == "query":
        result = kg.query(
            type_filter=data.get("type"),
            label_filter=data.get("label"),
            property_filter=data.get("properties"),
        )
        return _result_dict(result)

    if operation == "traverse":
        result = kg.traverse(
            start_id=data.get("start_id", ""),
            max_depth=data.get("max_depth", 3),
            relation_filter=data.get("relation"),
        )
        return _result_dict(result)

    if operation == "search":
        result = kg.search(data.get("query", ""))
        return _result_dict(result)

    # ── Graph-level operations ────────────────────────────────────────
    if operation == "export":
        return kg.export_json()

    if operation == "import":
        count = kg.import_json(data.get("graph", {}) or {})
        return {"imported_nodes": count}

    if operation == "stats":
        return kg.stats()

    if operation == "save":
        kg.save()
        return {"saved": True, "storage_path": kg.stats()["storage_path"]}

    if operation == "seed_demo_data":
        return kg.seed_demo_data()

    raise ValueError(f"unknown KGP operation: {operation!r}")


# ══════════════════════════════════════════════════════════════════════════════
# IPP v0.2.8 surface
# ══════════════════════════════════════════════════════════════════════════════

def ipp_definition() -> IPPDefinition:
    """Load the declarative IPP Json File for this folder (F)."""
    return load_definition_file(_JSON_PATH)


def get_ipp_executor() -> IPPExecutor:
    """The folder's constructed IPP Executor (Ξ)."""
    from knowledge_graph.ipp_object import get_ipp_object
    return get_ipp_object().executor


def ipp_executor() -> IPPExecutor:
    """Register + return the knowledge_graph.kgp executor (compat name)."""
    register_ipp()
    return get_ipp_executor()


def execute_ipp(payload: dict[str, Any],
                context: Optional[ExecutionContext] = None) -> ExecutionResult:
    """Execute a KGP operation through the full guardrail envelope."""
    register_ipp()
    return get_registry().execute(NODE_ID, payload, context)


def register_ipp() -> str:
    """Register the knowledge_graph.kgp node in the decentralized registry."""
    get_registry().register_folder(_JSON_PATH.parent)
    return NODE_ID
