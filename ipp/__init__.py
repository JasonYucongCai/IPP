# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
ipp — Information Processing Protocol v0.2.8

Formal definition: IPP_v0.2.8_Specification.md

    F — IPP Json File   (declarative specification, one per node)
    I — IPP Interface   (runtime peer set, |I| = 2n + 1)
        I = { Γ (Constructor — independent agent),
              Ω_1..Ω_n (Objects — one per channel),
              Ξ_1..Ξ_n (Executors — one per channel) }

v0.2.8 multi-channel architecture: F declares a ``channels`` array —
n ≥ 1 independent channels, each a complete (object, executor) pair —
plus an optional ``internal_topology`` declaring directionally
connected internal edges with flow-control modes (blocking /
non_blocking / callback, Axiom X8).

v0.2.8 topology decoupling: F declares per-channel edge capability
spaces K_τ (possible edges only — Invariant I9); the realized topology
τ* is resolved by Γ against the graph context 𝒢 at construction (I10)
and built into each Ξ_k, mutable only through recall (re-wiring, I11;
internal re-spec, §8.3).

Constituents of this package:
    datatypes.py    — the formal type system (§2–§9)
    schema.py       — formal JSON schema, validators, μ migration (§2, §9)
    audit.py        — hash-chained provenance log ρ (Axiom X3, I6)
    object.py       — IPPObject Ω_k with lifecycle automaton (§4)
    executor.py     — IPPExecutor Ξ_k with guardrail envelope (§5)
    constructor.py  — IPPConstructor Γ with topology resolution (§3, §8)
    registry.py     — decentralized node registry + graph context 𝒢 (§3.2)
    api.py          — public surface + platform.harness

Usage:
    from ipp.api import auto_register, execute
    auto_register()
    result = execute("agents.acp", {"operation": "list_engines"})
"""

from ipp.api import (ExecutionContext, ExecutionResult, IPPConstructor,
                     IPPDefinition, IPPExecutor, IPPObject, add_channel,
                     auto_register, audit_read, audit_verify, construct,
                     execute, execute_channel, get_channel_info,
                     get_constructor, get_node_info, get_registry,
                     graph_context, hot_swap, list_nodes, recall_internal,
                     remove_channel, reset, resolve_topologies, rewire,
                     summary)

__version__ = "0.2.8"

__all__ = [
    "__version__",
    "ExecutionContext", "ExecutionResult", "IPPDefinition",
    "IPPObject", "IPPExecutor", "IPPConstructor",
    "get_registry", "get_constructor",
    "auto_register", "reset", "list_nodes", "construct", "execute",
    "hot_swap", "get_node_info", "get_channel_info", "graph_context",
    "resolve_topologies", "rewire", "recall_internal", "add_channel",
    "remove_channel", "summary", "audit_verify", "audit_read",
]
