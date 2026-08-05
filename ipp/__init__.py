# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
ipp — Information Processing Protocol v0.2.3

Formal definition: IPP_v0.2.3_Definition.md (§7.1–§7.12)

    F — IPP Json File   (declarative specification, one per node)
    I — IPP Interface   (runtime peer triple)
        I = { Γ (Constructor — independent agent),
              Ω (Object — the node),
              Ξ (Executor — edge connector / runtime enforcer) }

Constituents of this package:
    datatypes.py    — the formal type system (§7.2–§7.6)
    schema.py       — formal JSON schema, validators, μ migration (§7.2, §7.9, §7.11)
    audit.py        — hash-chained provenance log ρ (Axiom X3, I6)
    object.py       — IPPObject Ω with lifecycle automaton (§7.4)
    executor.py     — IPPExecutor Ξ with guardrail envelope (§7.5)
    constructor.py  — IPPConstructor Γ with recall semantics (§7.8)
    registry.py     — decentralized node registry
    api.py          — public surface + platform.harness

Usage:
    from ipp.api import auto_register, execute
    auto_register()
    result = execute("agents.acp", {"operation": "list_engines"})
"""

from ipp.api import (ExecutionContext, ExecutionResult, IPPConstructor,
                     IPPDefinition, IPPExecutor, IPPObject, auto_register,
                     audit_read, audit_verify, construct, execute,
                     get_constructor, get_node_info, get_registry, hot_swap,
                     list_nodes, reset, summary)

__version__ = "0.2.3"

__all__ = [
    "__version__",
    "ExecutionContext", "ExecutionResult", "IPPDefinition",
    "IPPObject", "IPPExecutor", "IPPConstructor",
    "get_registry", "get_constructor",
    "auto_register", "reset", "list_nodes", "construct", "execute",
    "hot_swap", "get_node_info", "summary", "audit_verify", "audit_read",
]
