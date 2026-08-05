# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
knowledge_graph package — Knowledge Graph Protocol (KGP) implementation.

A decentralized knowledge store where facts are modeled as a graph
of entities (nodes) connected by relations (edges). Each IPP in the
system can query, update, and traverse the graph via the IPP executor.

The IPP surface (ipp_definition/ipp_executor/execute_ipp/register_ipp)
lives in ipp_executor.py; the implementation lives in graph.py.

Exports (via the IPP executor surface):
  • KnowledgeGraphAPI  — CRUD for nodes/edges, traversal, search, persistence
  • get_knowledge_graph — Singleton accessor
"""

from knowledge_graph.ipp_executor import (
    KnowledgeGraphAPI, get_knowledge_graph,
    KGNode, KGEdge, KGQueryResult,
    # IPP v0.2.2 surface
    ipp_definition, ipp_executor, execute_ipp, register_ipp,
)

__all__ = ["KnowledgeGraphAPI", "get_knowledge_graph",
           "KGNode", "KGEdge", "KGQueryResult",
           "ipp_definition", "ipp_executor", "execute_ipp", "register_ipp"]
