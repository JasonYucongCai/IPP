# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
ipp/api.py — IPP v0.2.8 Public Surface + platform.harness realization

The single entry point for the platform:

    auto_register()                — discover & register all nodes
    execute(node_id, payload)      — guarded execution through the
                                     default-channel Ξ (per-channel via
                                     ``channel_id``)
    construct(node_id)             — (Ω, Ξ) pair, return default Ω
    hot_swap(node_id, declaration) — Γ recall, atomic replacement (I4)
    graph_context()                — 𝒢 := (𝒩, ℰ_cand, 𝒫_sup) for Γ
    resolve_topologies()           — deployment wiring: Γ resolves τ*_k
                                     for every channel against 𝒢 (I10)
    rewire(node_id, [channel], [𝒢']) — γ_Ξ ↝ Γ re-wiring (I11)
    recall_internal(node_id, topo) — internal topology re-spec (§8.3)
    add_channel / remove_channel   — channel hot-add / drain+destroy
    audit_verify() / audit_read()  — provenance services (I6, X3)
    summary() / list_nodes()       — registry introspection

The root IPP Json File declares ``platform.harness`` — the supervisor
node. Its realization lives here (the harness is the platform itself:
registration, construction, dispatch, audit), realizing Invariant I8:
Γ is external to every F, yet recallable from within the runtime triple.

v0.2.8 — the harness is a MULTI-CHANNEL node: channel ``default``
(directive routing) and channel ``supervision`` (a monitoring channel
fed by an internal edge default → supervision, mode non_blocking,
Axiom X8/X9). Every harness directive output is copied onto the
supervision channel, whose process records a bounded supervision
summary into its own state — an intra-node processing pipeline
declared in F.internal_topology (§2.5).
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
    "execute_channel", "hot_swap", "get_node_info", "graph_context",
    "resolve_topologies", "rewire", "recall_internal", "add_channel",
    "remove_channel", "get_channel_info", "audit_verify", "audit_read",
    "summary", "get_harness_executor",
]

logger = logging.getLogger("ipp.api")

HARNESS_NODE = "platform.harness"
HARNESS_SUPERVISION_CHANNEL = "supervision"


# ══════════════════════════════════════════════════════════════════════════════
# platform.harness — the supervisor node (realized by the ipp package)
# ══════════════════════════════════════════════════════════════════════════════

def _harness_handler(payload: dict[str, Any],
                     context: ExecutionContext) -> Any:
    """The harness process: directive routing over the whole topology.

    operation ∈ {execute, construct, hot_swap, list_nodes, node_info,
                 graph_context, resolve_topologies, rewire,
                 recall_internal, add_channel, remove_channel,
                 channel_info, audit_read, audit_verify, reset}
    """
    from ipp.api import (add_channel, audit_read, audit_verify, construct,
                         execute, get_channel_info, get_node_info,
                         graph_context, hot_swap, list_nodes,
                         recall_internal, remove_channel, reset,
                         resolve_topologies, rewire)
    operation = (payload or {}).get("operation", "")
    data = (payload or {}).get("data", {}) or {}

    if operation == "execute":
        result = execute(data.get("node_id", ""),
                         data.get("payload", {}) or {},
                         context,
                         channel_id=data.get("channel_id", ""))
        return {"status": result.status,
                "node_id": data.get("node_id", ""),
                "channel_id": result.record.channel_id,
                "output": result.output,
                "record": result.record.to_dict()}

    if operation == "construct":
        node_id = data.get("node_id", "")
        obj = construct(node_id)
        return {"constructed": node_id,
                "generation": getattr(obj, "generation", 0),
                "node_id": obj.node_id,
                "channel_id": getattr(obj, "channel_id", "default")}

    if operation == "hot_swap":
        node_id = data.get("node_id", "")
        new_obj, new_ex = hot_swap(node_id, data.get("definition", {}))
        return {"swapped": node_id, "generation": new_ex.generation}

    if operation == "list_nodes":
        return {"nodes": list_nodes()}

    if operation == "node_info":
        return {"node_info": get_node_info(data.get("node_id", ""))}

    if operation == "channel_info":
        return {"channel_info": get_channel_info(
            data.get("node_id", ""), data.get("channel_id", ""))}

    if operation == "graph_context":
        return {"graph_context": graph_context()}

    if operation == "resolve_topologies":
        return {"resolved": resolve_topologies()}

    if operation == "rewire":
        return {"rewired": rewire(data.get("node_id", ""),
                                  data.get("channel_id", ""),
                                  data.get("graph_context"))}

    if operation == "recall_internal":
        return {"internal_topology": recall_internal(
            data.get("node_id", ""),
            data.get("internal_topology", {}) or {})}

    if operation == "add_channel":
        return {"added": add_channel(
            data.get("node_id", ""),
            data.get("declaration", {}) or {},
            data.get("internal_topology"))}

    if operation == "remove_channel":
        return {"removed": remove_channel(
            data.get("node_id", ""), data.get("channel_id", ""))}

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


def _supervision_handler(payload: dict[str, Any],
                         context: ExecutionContext) -> Any:
    """The harness's supervision channel process (Ω_supervision).

    Receives a copy of every harness directive output via the internal
    edge ``default → supervision`` (non_blocking, Axiom X8). Records
    the latest supervision summary into its own state σ_Ω via the
    Axiom O3 state patch (``_state`` key) — cross-channel state
    isolation (Axiom O5, Theorem 1d): never touches the default
    channel's state.
    """
    from ipp.datatypes import utcnow
    summary_ = {
        "ts": utcnow(),
        "origin_channel": context.source_channel_id or "default",
        "payload_keys": sorted((payload or {}).keys())[:8],
        "payload_snippet": str(payload)[:120],
    }
    return {"supervised": True, "summary": summary_,
            "_state": {"session_data": {"latest_supervision": summary_}}}


class HarnessIPPObject(IPPObject):
    """Ω of platform.harness default channel — the supervisor node."""

    def __init__(self, definition: IPPDefinition,
                 constructor: Optional[IPPConstructor] = None,
                 handler: Optional[Any] = None,
                 channel_id: str = "default"):
        super().__init__(definition, handler=handler or _harness_handler,
                         constructor=constructor, channel_id=channel_id)


class HarnessSupervisionIPPObject(HarnessIPPObject):
    """Ω of platform.harness ``supervision`` channel — the intra-node
    monitoring process fed by the internal edge."""

    def __init__(self, definition: IPPDefinition,
                 constructor: Optional[IPPConstructor] = None,
                 handler: Optional[Any] = None,
                 channel_id: str = "supervision"):
        super().__init__(definition, handler=handler or _supervision_handler,
                         constructor=constructor, channel_id=channel_id)


class HarnessIPPExecutor(IPPExecutor):
    """Ξ of platform.harness — guardrail envelope over the supervisor."""


def _register_harness(registry: IPPRegistry, root: Path | str) -> str:
    """Bind platform.harness from the root ipp.json (used by auto_register).

    v0.2.8: constructs BOTH channels (default + supervision) and wires
    the internal edge default → supervision (Γ, Step 6) exactly as
    declared in F.internal_topology.
    """
    root = Path(root)
    json_path = root / "ipp.json"
    definition = load_definition_file(json_path)
    node_id = definition.node_id
    if registry.has_node(node_id):
        return node_id
    obj = HarnessIPPObject(definition, channel_id="default")
    ex = HarnessIPPExecutor(definition, obj=obj, base_path=str(root),
                            channel_id="default")
    ex.bind_object(obj)
    obj.construct()
    ex.activate()
    channels = None
    if definition.has_channel(HARNESS_SUPERVISION_CHANNEL):
        sup_obj = HarnessSupervisionIPPObject(definition)
        sup_ex = HarnessIPPExecutor(definition, obj=sup_obj,
                                    base_path=str(root),
                                    channel_id=HARNESS_SUPERVISION_CHANNEL)
        sup_ex.bind_object(sup_obj)
        sup_obj.construct()
        sup_ex.activate()
        channels = {"default": (obj, ex),
                    HARNESS_SUPERVISION_CHANNEL: (sup_obj, sup_ex)}
    registry.register_node(node_id, definition, obj, ex, ".",
                           str(json_path), str(root), channels=channels)
    # Step 6 — wire the internal edge into the channel tables.
    if channels:
        registry.constructor._wire_internal(definition, channels)
    return node_id


def get_harness_executor() -> IPPExecutor:
    """Construct (once) and return the platform.harness executor
    (default channel)."""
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
            expected_checksum: str = "",
            channel_id: str = "") -> ExecutionResult:
    """Guarded execution through the node's Ξ envelope.

    ``channel_id`` selects the channel (default: the node's default
    channel; v0.2.8 multi-channel routing — context.channel_id is used
    when channel_id is empty and the context carries one).
    expected_checksum enables upstream ι_pre verification (a checksum
    mismatch is rejected before π / Ω.execute — §7.5.6).
    """
    if channel_id or (context is not None and context.channel_id):
        return get_registry().execute_channel(
            node_id, channel_id or context.channel_id, payload, context,
            expected_checksum)
    return get_registry().execute(node_id, payload, context,
                                  expected_checksum)


def execute_channel(node_id: str, channel_id: str, payload: dict[str, Any],
                    context: Optional[ExecutionContext] = None,
                    expected_checksum: str = "") -> ExecutionResult:
    """Guarded execution through a SPECIFIC channel's Ξ envelope
    (v0.2.8 multi-channel dispatch, I12–I14)."""
    return get_registry().execute_channel(node_id, channel_id, payload,
                                          context, expected_checksum)


def hot_swap(node_id: str,
             declaration: dict[str, Any] | IPPDefinition) -> tuple:
    """Γ recall — re-construct the node's channel peer set with a
    modified declaration and atomically replace it (Invariant I4 / I5)."""
    return get_registry().hot_swap(node_id, declaration)


def get_node_info(node_id: str) -> dict[str, Any]:
    """Runtime metadata for a node (definition, Σ_Ω, Σ_Ξ, K_τ, τ*)."""
    return get_registry().get_node_info(node_id)


def get_channel_info(node_id: str, channel_id: str) -> dict[str, Any]:
    """Runtime metadata for one channel (Ω_k, Ξ_k)."""
    return get_registry().get_channel_info(node_id, channel_id)


def graph_context() -> dict[str, Any]:
    """𝒢 := (𝒩, ℰ_cand, 𝒫_sup) — the deployment's graph context (§3.2).

    Consulted by Γ for topology resolution: the registry of available
    nodes with per-channel capability spaces, the candidate edge set,
    and the supervisor intent.
    """
    return get_registry().graph_context()


def resolve_topologies() -> dict[str, Any]:
    """Deployment wiring (I10): Γ resolves τ*_k for every channel
    against 𝒢.

    The same F, unchanged, is realized with the wiring that fits the
    live registry (Theorem 6); every resolution is audited (Λ8).
    """
    return get_registry().resolve_topologies()


def rewire(node_id: str, channel_id: str = "",
           graph_context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """I11 — γ_Ξ ↝ Γ re-wiring: re-resolve one channel's τ* atomically.

    The Json File is never edited (re-wiring is exactly a recall event).
    """
    return get_registry().rewire(node_id, channel_id, graph_context)


def recall_internal(node_id: str,
                    internal_topology: dict[str, Any]) -> dict[str, Any]:
    """Internal topology re-spec (§8.3): Γ(F[internal_topology ← E_int']).

    All channels of the node are atomically re-wired (I^out / I^in).
    The Json File is never edited by this operation (I11).
    """
    return get_registry().recall_internal(node_id, internal_topology)


def add_channel(node_id: str, declaration: dict[str, Any],
                internal_topology: Optional[dict[str, Any]] = None
                ) -> dict[str, Any]:
    """Channel hot-add (§6.3): Γ constructs (Ω_{n+1}, Ξ_{n+1})."""
    return get_registry().add_channel(node_id, declaration,
                                      internal_topology=internal_topology)


def remove_channel(node_id: str, channel_id: str) -> dict[str, Any]:
    """Channel removal (§6.3): drain + destroy channel k; incident
    internal edges dropped (I15 re-wire)."""
    return get_registry().remove_channel(node_id, channel_id)


def summary() -> dict[str, Any]:
    """Platform summary: node counts + version."""
    return get_registry().summary()


# ══════════════════════════════════════════════════════════════════════════════
# Provenance services (Invariant I6 / Axiom X3)
# ══════════════════════════════════════════════════════════════════════════════

def audit_read(limit: int = 50, node_id: str = "",
               channel_id: str = "") -> list[dict]:
    """Read audit records (most recent first), optionally per node /
    per channel (v0.2.8 multi-channel provenance)."""
    reg = get_registry()
    if node_id:
        if channel_id:
            return reg.get_channel_executor(node_id, channel_id) \
                .audit_log.read(limit, node_id)
        return reg.get_executor(node_id).audit_log.read(limit, node_id)
    records: list[dict] = []
    for nid in reg.list_nodes():
        for cid in reg.list_channels(nid):
            records.extend(reg.get_channel_executor(nid, cid)
                           .audit_log.read(limit, nid))
    records.sort(key=lambda r: r.get("invocation_ts", ""), reverse=True)
    return records[:limit]


def audit_verify() -> tuple[bool, str]:
    """Verify the hash chain of every channel's audit log (Axiom X3)."""
    reg = get_registry()
    nodes = reg.list_nodes()
    chains = 0
    for nid in nodes:
        for cid in reg.list_channels(nid):
            ok, detail = reg.get_channel_executor(nid, cid) \
                .audit_log.verify()
            if not ok:
                return False, f"{nid}/{cid}: {detail}"
            chains += 1
    return True, f"{chains} channel chains verified"


def audit_verify_node(node_id: str) -> tuple[bool, str]:
    """Verify one node's audit chain."""
    return get_registry().get_executor(node_id).audit_log.verify()
