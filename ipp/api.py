# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
ipp/api.py — IPP v0.2.3 Public Surface + platform.harness realization

The single entry point for the platform:

    auto_register()                — discover & register all nodes
    execute(node_id, payload)      — guarded execution through Ξ
    construct(node_id)             — (Ω, Ξ) pair, return Ω
    hot_swap(node_id, declaration) — Γ recall, atomic replacement (I4)
    audit_verify() / audit_read()  — provenance services (I6, X3)
    summary() / list_nodes()       — registry introspection

The root IPP Json File declares ``platform.harness`` — the supervisor
node. Its realization lives here (the harness is the platform itself:
registration, construction, dispatch, audit), realizing Invariant I8:
Γ is external to every F, yet recallable from within the runtime triple.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from ipp.audit import AuditLog
from ipp.constructor import IPPConstructor
from ipp.datatypes import (ExecutionContext, ExecutionResult, IPPDefinition,
                           IPPExecutorDeclaration, IPPObjectDeclaration)
from ipp.executor import IPPExecutor
from ipp.object import IPPObject
from ipp.registry import IPPRegistry, get_registry
from ipp.schema import load_definition_file

__all__ = [
    "ExecutionContext", "ExecutionResult", "IPPDefinition", "IPPObject",
    "IPPExecutor", "IPPConstructor", "get_registry", "get_constructor",
    "auto_register", "reset", "list_nodes", "construct", "execute",
    "hot_swap", "get_node_info", "audit_verify", "audit_read", "summary",
    "get_harness_executor",
]

logger = logging.getLogger("ipp.api")

HARNESS_NODE = "platform.harness"


# ══════════════════════════════════════════════════════════════════════════════
# platform.harness — the supervisor node (realized by the ipp package)
# ══════════════════════════════════════════════════════════════════════════════

def _harness_handler(payload: dict[str, Any],
                     context: ExecutionContext) -> Any:
    """The harness process: directive routing over the whole topology.

    operation ∈ {execute, construct, hot_swap, list_nodes, node_info,
                 audit_read, audit_verify, reset}
    """
    from ipp.api import (audit_read, audit_verify, construct, execute,
                         get_node_info, hot_swap, list_nodes, reset)
    operation = (payload or {}).get("operation", "")
    data = (payload or {}).get("data", {}) or {}

    if operation == "execute":
        result = execute(data.get("node_id", ""),
                         data.get("payload", {}) or {},
                         context)
        return {"status": result.status,
                "node_id": data.get("node_id", ""),
                "output": result.output,
                "record": result.record.to_dict()}

    if operation == "construct":
        node_id = data.get("node_id", "")
        obj = construct(node_id)
        return {"constructed": node_id,
                "generation": getattr(obj, "generation", 0),
                "node_id": obj.node_id}

    if operation == "hot_swap":
        node_id = data.get("node_id", "")
        new_obj, new_ex = hot_swap(node_id, data.get("definition", {}))
        return {"swapped": node_id, "generation": new_ex.generation}

    if operation == "list_nodes":
        return {"nodes": list_nodes()}

    if operation == "node_info":
        return {"node_info": get_node_info(data.get("node_id", ""))}

    if operation == "audit_read":
        return {"records": audit_read(limit=int(data.get("limit", 50)),
                                      node_id=data.get("node_id", ""))}

    if operation == "audit_verify":
        ok, detail = audit_verify()
        return {"verified": ok, "detail": detail}

    if operation == "reset":
        reset()
        return {"reset": True}

    raise ValueError(f"unknown harness operation: {operation!r}")


class HarnessIPPObject(IPPObject):
    """Ω of platform.harness — the supervisor node."""

    def __init__(self, definition: IPPDefinition,
                 constructor: Optional[IPPConstructor] = None):
        super().__init__(definition, handler=_harness_handler,
                         constructor=constructor)


class HarnessIPPExecutor(IPPExecutor):
    """Ξ of platform.harness — guardrail envelope over the supervisor."""


def _register_harness(registry: IPPRegistry, root: Path | str) -> str:
    """Bind platform.harness from the root ipp.json (used by auto_register)."""
    root = Path(root)
    json_path = root / "ipp.json"
    definition = load_definition_file(json_path)
    node_id = definition.node_id
    if registry.has_node(node_id):
        return node_id
    obj = HarnessIPPObject(definition)
    ex = HarnessIPPExecutor(definition, obj=obj, base_path=str(root))
    ex.bind_object(obj)
    obj.construct()
    ex.activate()
    registry.register_node(node_id, definition, obj, ex, ".",
                           str(json_path), str(root))
    return node_id


def get_harness_executor() -> IPPExecutor:
    """Construct (once) and return the platform.harness executor."""
    reg = get_registry()
    if not reg.has_node(HARNESS_NODE):
        root = reg.root or Path.cwd()
        _register_harness(reg, root)
    return reg.get_executor(HARNESS_NODE)


# ══════════════════════════════════════════════════════════════════════════════
# Registry facade
# ══════════════════════════════════════════════════════════════════════════════

def get_constructor() -> IPPConstructor:
    """The process-wide Γ (constructor agent)."""
    return get_registry().constructor


def auto_register(root: Optional[Path | str] = None) -> int:
    """Discover every ipp.json under ``root`` (default: cwd) and
    register all nodes. Returns the number of Json Files processed."""
    return get_registry().auto_register(root)


def reset() -> None:
    """Clear the registry (all nodes unregistered)."""
    get_registry().reset()


def list_nodes() -> list[str]:
    """Node ids of all registered nodes."""
    return get_registry().list_nodes()


def construct(node_id: str) -> IPPObject:
    """Ensure (Ω, Ξ) exist for the node; returns Ω (the pair is linked)."""
    return get_registry().construct(node_id)


def execute(node_id: str, payload: dict[str, Any],
            context: Optional[ExecutionContext] = None,
            expected_checksum: str = "") -> ExecutionResult:
    """Guarded execution through the node's Ξ envelope.

    expected_checksum enables upstream ι_pre verification (a checksum
    mismatch is rejected before π / Ω.execute — §7.5.6).
    """
    return get_registry().execute(node_id, payload, context,
                                  expected_checksum)


def hot_swap(node_id: str,
             declaration: dict[str, Any] | IPPDefinition) -> tuple:
    """Γ recall — re-construct the pair with a modified declaration and
    atomically replace it (Invariant I4 / I5)."""
    return get_registry().hot_swap(node_id, declaration)


def get_node_info(node_id: str) -> dict[str, Any]:
    """Runtime metadata for a node (definition, Σ_Ω, Σ_Ξ, topology)."""
    return get_registry().get_node_info(node_id)


def summary() -> dict[str, Any]:
    """Platform summary: node counts + version."""
    return get_registry().summary()


# ══════════════════════════════════════════════════════════════════════════════
# Provenance services (Invariant I6 / Axiom X3)
# ══════════════════════════════════════════════════════════════════════════════

def audit_read(limit: int = 50, node_id: str = "") -> list[dict]:
    """Read audit records (most recent first), optionally per node."""
    reg = get_registry()
    if node_id:
        return reg.get_executor(node_id).audit_log.read(limit, node_id)
    records: list[dict] = []
    for nid in reg.list_nodes():
        records.extend(reg.get_executor(nid).audit_log.read(limit, nid))
    records.sort(key=lambda r: r.get("invocation_ts", ""), reverse=True)
    return records[:limit]


def audit_verify() -> tuple[bool, str]:
    """Verify the hash chain of every node's audit log (Axiom X3)."""
    reg = get_registry()
    nodes = reg.list_nodes()
    for nid in nodes:
        ok, detail = reg.get_executor(nid).audit_log.verify()
        if not ok:
            return False, f"{nid}: {detail}"
    return True, f"{len(nodes)} node chains verified"


def audit_verify_node(node_id: str) -> tuple[bool, str]:
    """Verify one node's audit chain."""
    return get_registry().get_executor(node_id).audit_log.verify()
