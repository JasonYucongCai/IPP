# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
knowledge_graph API — decentralized Knowledge Graph Protocol (KGP) interface.

This is the SINGLE public entry point for the knowledge_graph module.
All other modules should import from here, never from internal files.

The Knowledge Graph implements the KGP (Knowledge Graph Protocol) —
a decentralized IPP (Information Processing Protocol) that stores
and retrieves structured knowledge as a directed graph of entities
(nodes) connected by relations (edges).

Key concepts:
  • Node      — An entity with a type, label, and properties
  • Edge      — A directed relation connecting two nodes
  • Graph     — The complete set of nodes and edges
  • Query     — Find nodes/edges by type, label, property, or traversal

Architecture:
  KnowledgeGraphAPI (singleton via get_knowledge_graph())
    ├── add_node(id, type, label, properties)     — Create entity
    ├── get_node(id)                               — Retrieve entity
    ├── update_node(id, ...)                       — Modify entity
    ├── delete_node(id)                            — Remove entity
    ├── get_all_nodes()                            — List all entities
    ├── add_edge(source, target, relation, ...)    — Create relation
    ├── get_edges(node_id)                         — List edges for node
    ├── delete_edge(edge_id)                       — Remove relation
    ├── query(filter, traversal)                   — Search graph
    ├── traverse(start_id, max_depth)              — BFS/DFS traversal
    ├── export_json()                              — Serialize to JSON
    ├── import_json(data)                          — Deserialize from JSON
    ├── save()                                     — Persist to disk
    └── load()                                     — Load from disk

The graph is persisted as JSON in chat_history/.codex/knowledge_graph.json

Usage:
    from knowledge_graph import get_knowledge_graph

    kg = get_knowledge_graph()
    kg.add_node("python", "language", "Python", {
        "paradigm": "multi-paradigm", "typing": "dynamic"
    })
    kg.add_node("fastapi", "framework", "FastAPI", {
        "language": "python", "type": "web"
    })
    kg.add_edge("python", "fastapi", "has_framework")
    results = kg.query({"type": "language"})
    path = kg.traverse("python", max_depth=2)
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("codex.knowledge_graph")


# ──────────────────────────────────────────────────────────────────────────────
# Data Types
# ──────────────────────────────────────────────────────────────────────────────


@dataclass
class KGNode:
    """A node (entity) in the knowledge graph."""
    id: str
    type: str                           # e.g. "language", "framework", "concept"
    label: str                          # Human-readable name
    properties: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""

    def __post_init__(self):
        now = datetime.now().isoformat()
        if not self.created_at:
            self.created_at = now
        if not self.updated_at:
            self.updated_at = now

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> KGNode:
        return KGNode(**data)


@dataclass
class KGEdge:
    """A directed edge (relation) connecting two nodes."""
    id: str
    source_id: str                      # Source node ID
    target_id: str                      # Target node ID
    relation: str                       # e.g. "has_framework", "depends_on"
    properties: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""

    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now().isoformat()

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> KGEdge:
        return KGEdge(**data)


@dataclass
class KGQueryResult:
    """Result of a graph query or traversal."""
    nodes: list[KGNode] = field(default_factory=list)
    edges: list[KGEdge] = field(default_factory=list)
    path: list[list[KGNode | KGEdge]] = field(default_factory=list)
    total_nodes: int = 0
    total_edges: int = 0


# ──────────────────────────────────────────────────────────────────────────────
# Knowledge Graph Persistence Path
# ──────────────────────────────────────────────────────────────────────────────

def _default_storage_path() -> str:
    """Return the default path for graph JSON storage."""
    root = Path(__file__).resolve().parent.parent
    kg_dir = root / "chat_history" / ".codex"
    kg_dir.mkdir(parents=True, exist_ok=True)
    return str(kg_dir / "knowledge_graph.json")


# ──────────────────────────────────────────────────────────────────────────────
# Knowledge Graph API
# ──────────────────────────────────────────────────────────────────────────────


class KnowledgeGraphAPI:
    """Decentralized Knowledge Graph with CRUD, traversal, and persistence.

    This is a full IPP (Information Processing Protocol) implementation
    following the KGP (Knowledge Graph Protocol). It operates as a
    standalone service that can be accessed locally or exposed via API.

    Usage:
        kg = KnowledgeGraphAPI()
        kg.add_node("python", "language", "Python")
        kg.add_edge("python", "fastapi", "has_framework")
        kg.save()
    """

    def __init__(self, storage_path: str | None = None):
        self._nodes: dict[str, KGNode] = {}
        self._edges: dict[str, KGEdge] = {}
        self._adjacency: dict[str, list[str]] = {}  # node_id -> [edge_id, ...]
        self._storage_path = storage_path or _default_storage_path()
        self._load()

    # ── Node Operations ──────────────────────────────────────────────

    def add_node(
        self,
        node_id: str,
        type: str,
        label: str,
        properties: dict[str, Any] | None = None,
    ) -> KGNode:
        """Add a node (entity) to the graph.

        Args:
            node_id: Unique identifier (e.g. "python", "fastapi").
            type: Entity type (e.g. "language", "framework", "concept").
            label: Human-readable name (e.g. "Python", "FastAPI").
            properties: Optional key-value metadata.

        Returns:
            The created KGNode.
        """
        if node_id in self._nodes:
            logger.warning(f"Node {node_id!r} already exists, overwriting")
        node = KGNode(
            id=node_id,
            type=type,
            label=label,
            properties=properties or {},
        )
        self._nodes[node_id] = node
        self._adjacency.setdefault(node_id, [])
        logger.info(f"Added node: {node_id} ({type}: {label})")
        return node

    def get_node(self, node_id: str) -> KGNode | None:
        """Get a node by ID. Returns None if not found."""
        return self._nodes.get(node_id)

    def update_node(
        self,
        node_id: str,
        label: str | None = None,
        type: str | None = None,
        properties: dict[str, Any] | None = None,
    ) -> KGNode | None:
        """Update a node's attributes. Returns None if not found."""
        node = self._nodes.get(node_id)
        if not node:
            logger.warning(f"Node {node_id!r} not found")
            return None
        if label is not None:
            node.label = label
        if type is not None:
            node.type = type
        if properties is not None:
            node.properties.update(properties)
        node.updated_at = datetime.now().isoformat()
        return node

    def delete_node(self, node_id: str) -> bool:
        """Delete a node and all its edges. Returns True if deleted."""
        if node_id not in self._nodes:
            return False

        # Remove all edges connected to this node
        edges_to_remove = list(self._adjacency.get(node_id, []))
        for edge_id in edges_to_remove:
            self._delete_edge_by_id(edge_id)

        del self._nodes[node_id]
        self._adjacency.pop(node_id, None)
        logger.info(f"Deleted node: {node_id}")
        return True

    def get_all_nodes(self) -> list[KGNode]:
        """Return all nodes in the graph."""
        return list(self._nodes.values())

    def get_nodes_by_type(self, type: str) -> list[KGNode]:
        """Return all nodes of a given type."""
        return [n for n in self._nodes.values() if n.type == type]

    # ── Edge Operations ──────────────────────────────────────────────

    def add_edge(
        self,
        source_id: str,
        target_id: str,
        relation: str,
        properties: dict[str, Any] | None = None,
        edge_id: str | None = None,
    ) -> KGEdge | None:
        """Add a directed edge between two nodes.

        Args:
            source_id: Source node ID.
            target_id: Target node ID.
            relation: Relation type (e.g. "has_framework", "depends_on").
            properties: Optional metadata.
            edge_id: Optional custom edge ID (auto-generated if omitted).

        Returns:
            The created KGEdge, or None if source/target not found.
        """
        if source_id not in self._nodes:
            logger.warning(f"Source node {source_id!r} not found")
            return None
        if target_id not in self._nodes:
            logger.warning(f"Target node {target_id!r} not found")
            return None

        edge = KGEdge(
            id=edge_id or str(uuid.uuid4()),
            source_id=source_id,
            target_id=target_id,
            relation=relation,
            properties=properties or {},
        )
        self._edges[edge.id] = edge
        self._adjacency.setdefault(source_id, []).append(edge.id)
        self._adjacency.setdefault(target_id, []).append(edge.id)
        logger.info(f"Added edge: {source_id} --[{relation}]--> {target_id}")
        return edge

    def get_edges(self, node_id: str) -> list[KGEdge]:
        """Get all edges connected to a node."""
        edge_ids = self._adjacency.get(node_id, [])
        return [self._edges[eid] for eid in edge_ids if eid in self._edges]

    def get_edges_by_relation(self, relation: str) -> list[KGEdge]:
        """Get all edges with a given relation type."""
        return [e for e in self._edges.values() if e.relation == relation]

    def delete_edge(self, edge_id: str) -> bool:
        """Delete an edge by ID. Returns True if deleted."""
        return self._delete_edge_by_id(edge_id)

    def _delete_edge_by_id(self, edge_id: str) -> bool:
        """Internal: delete an edge and update adjacency."""
        edge = self._edges.pop(edge_id, None)
        if not edge:
            return False
        # Remove from adjacency lists
        for nid in (edge.source_id, edge.target_id):
            if nid in self._adjacency:
                self._adjacency[nid] = [e for e in self._adjacency[nid] if e != edge_id]
        return True

    # ── Query & Traversal ────────────────────────────────────────────

    def query(
        self,
        type_filter: str | None = None,
        label_filter: str | None = None,
        property_filter: dict[str, Any] | None = None,
    ) -> KGQueryResult:
        """Search nodes by type, label, and/or properties.

        Args:
            type_filter: Filter by node type.
            label_filter: Filter by node label (case-insensitive substring).
            property_filter: Filter by key-value pairs in properties.

        Returns:
            KGQueryResult with matching nodes and their connected edges.
        """
        matching_nodes = list(self._nodes.values())

        if type_filter:
            matching_nodes = [n for n in matching_nodes if n.type == type_filter]
        if label_filter:
            label_lower = label_filter.lower()
            matching_nodes = [n for n in matching_nodes if label_lower in n.label.lower()]
        if property_filter:
            for k, v in property_filter.items():
                matching_nodes = [
                    n for n in matching_nodes
                    if n.properties.get(k) == v
                ]

        # Collect edges connected to matching nodes
        matching_ids = {n.id for n in matching_nodes}
        matching_edges = [
            e for e in self._edges.values()
            if e.source_id in matching_ids or e.target_id in matching_ids
        ]

        return KGQueryResult(
            nodes=matching_nodes,
            edges=matching_edges,
            total_nodes=len(self._nodes),
            total_edges=len(self._edges),
        )

    def traverse(
        self,
        start_id: str,
        max_depth: int = 3,
        relation_filter: str | None = None,
    ) -> KGQueryResult:
        """BFS traversal of the graph starting from a node.

        Args:
            start_id: Starting node ID.
            max_depth: Maximum traversal depth.
            relation_filter: Only traverse edges with this relation.

        Returns:
            KGQueryResult with all reachable nodes, edges, and traversal paths.
        """
        if start_id not in self._nodes:
            return KGQueryResult(
                total_nodes=len(self._nodes),
                total_edges=len(self._edges),
            )

        visited_nodes: set[str] = {start_id}
        visited_edges: set[str] = set()
        traversal_path: list[list[KGNode | KGEdge]] = []
        current_level = [(start_id, None, 0)]  # (node_id, edge_id, depth)

        for _ in range(max_depth):
            next_level = []
            for node_id, edge_id, depth in current_level:
                if edge_id and edge_id in self._edges:
                    visited_edges.add(edge_id)
                    traversal_path.append([
                        self._nodes[node_id],
                        self._edges[edge_id],
                    ])

                for eid in self._adjacency.get(node_id, []):
                    edge = self._edges.get(eid)
                    if not edge:
                        continue
                    if relation_filter and edge.relation != relation_filter:
                        continue

                    neighbor = edge.target_id if edge.source_id == node_id else edge.source_id
                    if neighbor not in visited_nodes:
                        visited_nodes.add(neighbor)
                        visited_edges.add(eid)
                        next_level.append((neighbor, eid, depth + 1))

            if not next_level:
                break
            current_level = next_level

        return KGQueryResult(
            nodes=[self._nodes[nid] for nid in visited_nodes],
            edges=[self._edges[eid] for eid in visited_edges],
            path=traversal_path,
            total_nodes=len(self._nodes),
            total_edges=len(self._edges),
        )

    # ── Full-text / Semantic Query ───────────────────────────────────

    def search(self, query_text: str) -> KGQueryResult:
        """Simple full-text search across node labels, types, and properties.

        Args:
            query_text: Free-text search string (case-insensitive).

        Returns:
            KGQueryResult with matching nodes and their edges.
        """
        q = query_text.lower()
        matching_nodes = []
        for node in self._nodes.values():
            if (q in node.label.lower()
                    or q in node.type.lower()
                    or any(q in str(v).lower() for v in node.properties.values())):
                matching_nodes.append(node)

        matching_ids = {n.id for n in matching_nodes}
        matching_edges = [
            e for e in self._edges.values()
            if e.source_id in matching_ids or e.target_id in matching_ids
        ]

        return KGQueryResult(
            nodes=matching_nodes,
            edges=matching_edges,
            total_nodes=len(self._nodes),
            total_edges=len(self._edges),
        )

    # ── Statistics ───────────────────────────────────────────────────

    def stats(self) -> dict:
        """Return graph statistics."""
        type_counts: dict[str, int] = {}
        for node in self._nodes.values():
            type_counts[node.type] = type_counts.get(node.type, 0) + 1

        relation_counts: dict[str, int] = {}
        for edge in self._edges.values():
            relation_counts[edge.relation] = relation_counts.get(edge.relation, 0) + 1

        return {
            "total_nodes": len(self._nodes),
            "total_edges": len(self._edges),
            "node_types": type_counts,
            "relation_types": relation_counts,
            "storage_path": self._storage_path,
        }

    # ── Persistence ──────────────────────────────────────────────────

    def export_json(self) -> dict:
        """Export the entire graph as a serializable dictionary."""
        return {
            "version": "1.0",
            "exported_at": datetime.now().isoformat(),
            "nodes": [n.to_dict() for n in self._nodes.values()],
            "edges": [e.to_dict() for e in self._edges.values()],
            "stats": {
                "total_nodes": len(self._nodes),
                "total_edges": len(self._edges),
            },
        }

    def import_json(self, data: dict) -> int:
        """Import nodes and edges from a dictionary.

        Args:
            data: Dictionary with "nodes" and "edges" lists.

        Returns:
            Number of nodes imported.
        """
        count = 0
        for node_data in data.get("nodes", []):
            node = KGNode.from_dict(node_data)
            self._nodes[node.id] = node
            self._adjacency.setdefault(node.id, [])
            count += 1

        for edge_data in data.get("edges", []):
            edge = KGEdge.from_dict(edge_data)
            self._edges[edge.id] = edge
            self._adjacency.setdefault(edge.source_id, []).append(edge.id)
            self._adjacency.setdefault(edge.target_id, []).append(edge.id)

        logger.info(f"Imported {count} nodes and {len(data.get('edges', []))} edges")
        return count

    def save(self) -> None:
        """Persist the graph to disk as JSON."""
        data = self.export_json()
        os.makedirs(os.path.dirname(self._storage_path), exist_ok=True)
        with open(self._storage_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        logger.info(f"Knowledge graph saved to {self._storage_path}")

    def _load(self) -> None:
        """Load the graph from disk if it exists."""
        if not os.path.exists(self._storage_path):
            logger.info(f"No existing graph at {self._storage_path}, starting fresh")
            return
        try:
            with open(self._storage_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.import_json(data)
            logger.info(
                f"Loaded knowledge graph from {self._storage_path}: "
                f"{len(self._nodes)} nodes, {len(self._edges)} edges"
            )
        except (json.JSONDecodeError, KeyError) as e:
            logger.warning(f"Failed to load graph from {self._storage_path}: {e}")

    # ── Demo Seed Data ───────────────────────────────────────────────

    def seed_demo_data(self) -> dict:
        """Populate the graph with demo data about AI, protein science,
        AlphaFold3, and quantum computing.

        Adds curated concept nodes and relationships. Safe to call
        multiple times (skips existing nodes). Call save() afterward
        to persist.

        Returns:
            Dict with counts: {"nodes_added": int, "edges_added": int}
        """
        concepts = {
            "ai": ("concept", "Artificial Intelligence",
                   {"field": "computer science", "subfields": "ML, NLP, CV, Robotics"}),
            "machine_learning": ("concept", "Machine Learning",
                                 {"paradigm": "supervised, unsupervised, reinforcement"}),
            "deep_learning": ("concept", "Deep Learning",
                              {"architecture": "neural networks", "key_innovation": "backpropagation"}),
            "large_language_model": ("model", "Large Language Model (LLM)",
                                     {"examples": "GPT-4, DeepSeek V4, Claude, LLaMA",
                                      "context_window": "up to 1M tokens"}),
            "deepseek": ("model", "DeepSeek V4",
                         {"provider": "DeepSeek", "context": "1M tokens",
                          "models": "deepseek-v4-pro, deepseek-v4-flash"}),
            "transformer": ("architecture", "Transformer",
                            {"introduced": "2017", "paper": "Attention Is All You Need",
                             "key_components": "self-attention, multi-head attention, feed-forward"}),
            "retrieval_augmented_generation": ("technique", "Retrieval-Augmented Generation (RAG)",
                                               {"benefit": "grounded responses, reduced hallucination"}),
            "mcp": ("protocol", "Model Context Protocol",
                    {"purpose": "standardized tool access for LLMs",
                     "transport": "stdio, SSE", "version": "2024-11-05"}),
            "protein": ("concept", "Protein",
                        {"function": "building blocks of life",
                         "structure_levels": "primary, secondary, tertiary, quaternary"}),
            "protein_folding": ("concept", "Protein Folding",
                                {"challenge": "predicting 3D structure from amino acid sequence",
                                 "significance": "determines protein function"}),
            "structural_biology": ("field", "Structural Biology",
                                   {"methods": "X-ray crystallography, NMR, cryo-EM",
                                    "goal": "determine 3D structures of biomolecules"}),
            "amino_acid": ("concept", "Amino Acid",
                           {"count": "20 standard", "role": "building blocks of proteins"}),
            "gene": ("concept", "Gene",
                     {"function": "encodes proteins", "central_dogma": "DNA -> RNA -> Protein"}),
            "dna": ("concept", "DNA (Deoxyribonucleic Acid)",
                    {"structure": "double helix", "discovery": "Watson & Crick, 1953"}),
            "rna": ("concept", "RNA (Ribonucleic Acid)",
                    {"types": "mRNA, tRNA, rRNA", "role": "protein synthesis"}),
            "drug_discovery": ("field", "Drug Discovery",
                               {"ai_impact": "accelerates target identification and molecule design"}),
            "alphafold": ("technology", "AlphaFold",
                          {"developer": "DeepMind (Google)",
                           "version": "AlphaFold, AlphaFold2, AlphaFold3"}),
            "alphafold2": ("technology", "AlphaFold2",
                           {"release": "2021", "CASP14": "achieved atomic-level accuracy",
                            "impact": "50-year protein folding problem solved"}),
            "alphafold3": ("technology", "AlphaFold3",
                           {"release": "2024",
                            "capability": "protein-ligand, protein-DNA, protein-RNA interactions",
                            "innovation": "diffusion-based architecture"}),
            "deepmind": ("organization", "DeepMind",
                         {"parent": "Google", "headquarters": "London, UK",
                          "notable": "AlphaGo, AlphaFold, AlphaZero"}),
            "protein_data_bank": ("database", "Protein Data Bank (PDB)",
                                  {"content": "200,000+ protein structures",
                                   "role": "foundational resource for structural biology"}),
            "casp": ("competition", "CASP (Critical Assessment of Structure Prediction)",
                     {"purpose": "biannual protein structure prediction competition",
                      "significance": "gold standard for evaluating methods"}),
            "cryo_em": ("technique", "Cryo-Electron Microscopy (cryo-EM)",
                        {"award": "Nobel Prize in Chemistry 2017",
                         "advantage": "visualizes proteins in near-native state"}),
            "quantum_computing": ("concept", "Quantum Computing",
                                  {"paradigm": "quantum mechanics",
                                   "units": "qubits (superposition, entanglement)"}),
            "qubit": ("concept", "Qubit (Quantum Bit)",
                      {"property": "superposition, entanglement, interference"}),
            "quantum_supremacy": ("milestone", "Quantum Supremacy",
                                  {"achieved": "Google Sycamore, 2019",
                                   "meaning": "solves problem infeasible for classical computers"}),
            "quantum_error_correction": ("technique", "Quantum Error Correction",
                                         {"challenge": "fragile qubits require active correction",
                                          "approaches": "surface codes, Shor code, Steane code"}),
            "qiskit": ("framework", "Qiskit",
                       {"developer": "IBM", "language": "Python",
                        "purpose": "quantum circuit design and simulation"}),
            "shors_algorithm": ("algorithm", "Shor's Algorithm",
                                {"purpose": "integer factorization",
                                 "implication": "breaks RSA encryption"}),
            "grovers_algorithm": ("algorithm", "Grover's Algorithm",
                                  {"purpose": "unsorted database search",
                                   "speedup": "quadratic"}),
            "quantum_machine_learning": ("field", "Quantum Machine Learning",
                                         {"promise": "exponential speedup for certain ML tasks",
                                          "challenges": "noisy hardware, limited qubits"}),
            "ai_drug_discovery": ("application", "AI in Drug Discovery",
                                  {"companies": "Insilico Medicine, Recursion, Atomwise"}),
            "ai_protein_design": ("application", "AI-Driven Protein Design",
                                  {"tools": "ProteinMPNN, RFdiffusion, AlphaFold3"}),
            "quantum_chemistry": ("field", "Quantum Chemistry",
                                  {"application": "simulate molecular interactions at quantum level"}),
            "protenix": ("technology", "Protenix",
                         {"type": "open-source AlphaFold3 alternative",
                          "significance": "open-source protein-ligand prediction"}),
        }

        # Relationships
        edges = [
            ("ai", "machine_learning", "subfield_of"),
            ("machine_learning", "deep_learning", "subfield_of"),
            ("deep_learning", "transformer", "uses_architecture"),
            ("transformer", "large_language_model", "enables"),
            ("large_language_model", "deepseek", "example_of"),
            ("large_language_model", "retrieval_augmented_generation", "enhanced_by"),
            ("mcp", "large_language_model", "extends"),
            ("protein", "amino_acid", "composed_of"),
            ("protein", "protein_folding", "undergoes"),
            ("protein", "gene", "encoded_by"),
            ("gene", "dna", "contained_in"),
            ("dna", "rna", "transcribed_to"),
            ("protein_folding", "structural_biology", "studied_in"),
            ("structural_biology", "cryo_em", "uses_technique"),
            ("structural_biology", "protein_data_bank", "uses_database"),
            ("protein_folding", "casp", "evaluated_in"),
            ("deepmind", "alphafold", "developed"),
            ("alphafold", "alphafold2", "evolved_to"),
            ("alphafold2", "alphafold3", "evolved_to"),
            ("alphafold", "protein_folding", "solves"),
            ("alphafold2", "casp", "won"),
            ("alphafold3", "drug_discovery", "enables"),
            ("alphafold3", "protenix", "alternative_to"),
            ("alphafold3", "ai_drug_discovery", "powers"),
            ("ai", "alphafold", "enables"),
            ("deep_learning", "alphafold", "powers"),
            ("deep_learning", "ai_protein_design", "powers"),
            ("ai", "drug_discovery", "accelerates"),
            ("ai", "ai_drug_discovery", "foundation_of"),
            ("ai_protein_design", "protein_folding", "applied_to"),
            ("quantum_computing", "qubit", "based_on"),
            ("quantum_computing", "quantum_supremacy", "demonstrated_by"),
            ("quantum_computing", "quantum_error_correction", "requires"),
            ("quantum_computing", "qiskit", "programmed_with"),
            ("quantum_computing", "shors_algorithm", "enables"),
            ("quantum_computing", "grovers_algorithm", "enables"),
            ("quantum_computing", "quantum_machine_learning", "subfield_of"),
            ("quantum_machine_learning", "machine_learning", "intersects_with"),
            ("quantum_chemistry", "quantum_computing", "powered_by"),
            ("quantum_chemistry", "drug_discovery", "applied_to"),
            ("ai", "quantum_machine_learning", "intersects_with"),
        ]

        nodes_added = 0
        edges_added = 0

        for node_id, (ntype, label, props) in concepts.items():
            if node_id not in self._nodes:
                self.add_node(node_id, ntype, label, props)
                nodes_added += 1

        for src, tgt, rel in edges:
            if src in self._nodes and tgt in self._nodes:
                # Check if edge already exists
                existing = self.get_edges(src)
                if not any(e.target_id == tgt and e.relation == rel for e in existing):
                    self.add_edge(src, tgt, rel)
                    edges_added += 1

        logger.info(f"Seed demo data: {nodes_added} new nodes, {edges_added} new edges")
        return {"nodes_added": nodes_added, "edges_added": edges_added}


# ──────────────────────────────────────────────────────────────────────────────
# Singleton Accessor
# ──────────────────────────────────────────────────────────────────────────────

_kg_instance: KnowledgeGraphAPI | None = None


def get_knowledge_graph(storage_path: str | None = None) -> KnowledgeGraphAPI:
    """Get the singleton KnowledgeGraphAPI instance.

    Args:
        storage_path: Optional custom storage path (used only on first call).

    Returns:
        The shared KnowledgeGraphAPI instance.
    """
    global _kg_instance
    if _kg_instance is None:
        _kg_instance = KnowledgeGraphAPI(storage_path=storage_path)
    return _kg_instance


__all__ = [
    "KnowledgeGraphAPI", "get_knowledge_graph",
    "KGNode", "KGEdge", "KGQueryResult",
    # IPP v0.2.2
    "ipp_definition", "ipp_executor", "execute_ipp", "register_ipp",
]


# ══════════════════════════════════════════════════════════════════════════════
# IPP v0.2.2 surface — this module IS the IPP Executor for the
# knowledge_graph folder (see knowledge_graph/ipp.json)
# ══════════════════════════════════════════════════════════════════════════════

def ipp_definition():
    """Load the declarative IPP Json File (knowledge_graph/ipp.json)."""
    from knowledge_graph.ipp_executor import ipp_definition as _d
    return _d()


def ipp_executor():
    """Construct (once) and return the IPP Executor for knowledge_graph.kgp."""
    from knowledge_graph.ipp_executor import ipp_executor as _e
    return _e()


def execute_ipp(payload, context=None):
    """Execute a KGP operation through the IPP guardrail envelope.

    Returns an ExecutionResult with .output and .record (audit trail).
    """
    from knowledge_graph.ipp_executor import execute_ipp as _x
    return _x(payload, context)


def register_ipp():
    """Register the knowledge_graph.kgp node with the platform IPP registry."""
    from knowledge_graph.ipp_executor import register_ipp as _r
    return _r()
