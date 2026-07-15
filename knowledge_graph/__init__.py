"""
knowledge_graph package — Knowledge Graph Protocol (KGP) implementation.

A decentralized knowledge store where facts are modeled as a graph
of entities (nodes) connected by relations (edges). Each IPP in the
system can query, update, and traverse the graph via the public API.

Exports:
  • KnowledgeGraphAPI  — CRUD for nodes/edges, traversal, search, persistence
  • get_knowledge_graph — Singleton accessor
"""

from knowledge_graph.api import KnowledgeGraphAPI, get_knowledge_graph

__all__ = ["KnowledgeGraphAPI", "get_knowledge_graph"]
