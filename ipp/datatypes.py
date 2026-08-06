# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
ipp/datatypes.py — IPP v0.2.8 Core Type System

Formal datatypes for the Information Processing Protocol v0.2.8
(§2–§9 of the specification).

The protocol partitions into two orthogonal constituents (§1.1):

    F — IPP Json File   (declarative, static)   — one per node
    I — IPP Interface   (procedural, runtime)   — the runtime peer set
        I = { Γ (Constructor), Ω_1..Ω_n (Objects), Ξ_1..Ξ_n (Executors) }
        — |I| = 2n + 1 peers, pairwise independent (Theorems 1a–1d, 2)

The declarative side is mirrored by the ``IPPDefinition`` family of
dataclasses; the procedural side is mirrored by ``ExecutionContext``,
``ExecutionRecord``, ``GuardReport``, ``PolicyReport``,
``RoutingDecision`` and ``ExecutionResult``.

v0.2.8 multi-channel architecture (§1.2, §2.1): F declares an array of
``channels``, each a complete (ipp_object, ipp_executor) pair with a
unique ``channel_id``. An optional ``internal_topology`` declares
directionally connected internal edges between channels (§1.3, §2.5)
with flow-control modes blocking / non_blocking / callback (X8).

v0.2.8 topology decoupling (§1.4, §2.3, §7): the Json File declares the
*edge capability space* ``K_τ`` per channel (possible edges only —
Invariant I9); the concrete realized topology ``τ*`` is a constructed
runtime artifact of Ξ, resolved by Γ against the graph context 𝒢 at
construction time (§3.3, §8.2 Step 5) and mutable only through recall
(§6.3, I11). Internal edges are declarative — part of the node's design
(Theorem 6) — and wired into each executor by Γ at Step 6.

Layer-to-Port mapping (§7.1, Theorem 3):
    Λ_Ω = {Λ1..Λ4, Λ6}  → Port (core_flow / accommodation / template)
    Λ_Ξ = {Λ5, Λ7..Λ10} → IPPExecutorDeclaration (integrity / policy /
                           provenance / error_handling / edge_capabilities)
    Λ10 internal half   → internal_topology.edges (declared in F),
                          realized as I^out_k / I^in_k in each Ξ_k's τ*
"""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

IPP_VERSION = "0.2.8"
IPP_SCHEMA_URI = "https://ipp-spec.org/v0.2.8/schema.json"

CHECKSUM_ALGORITHMS = ("sha256", "sha512", "blake3")
AUDIT_LEVELS = ("none", "summary", "full")
ROUTING_MODES = ("unicast", "multicast", "broadcast", "anycast", "reduce")
COMPATIBILITY_MODES = ("exact", "convertible", "any")
ACKNOWLEDGMENT_MODES = ("optional", "required", "unsupported")
BACKPRESSURE_MODES = ("drop", "buffer", "block")
RESOLUTION_POLICIES = ("constructor_resolved", "supervisor_guided", "open")
BACKOFF_STRATEGIES = ("constant", "exponential", "jitter")
FLOW_MODES = ("blocking", "non_blocking", "callback")   # Definition 18
PORT_NAMES = ("input", "output")


# ══════════════════════════════════════════════════════════════════════════════
# Identity & time
# ══════════════════════════════════════════════════════════════════════════════

def new_id(prefix: str = "ipp") -> str:
    """Generate a globally unique execution id."""
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def utcnow() -> str:
    """ISO-8601 UTC timestamp used across the protocol."""
    return datetime.now(timezone.utc).isoformat()


def compute_checksum(payload: Any, algorithm: str = "sha256") -> str:
    """Deterministic checksum over an arbitrary payload.

    The Integrity guard ι maps Payload → {accept, reject} × Checksum
    (§7.5.2). Stable serialization keeps the checksum portable.
    """
    algorithm = algorithm if algorithm in CHECKSUM_ALGORITHMS else "sha256"
    data = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.new(algorithm, data).hexdigest()


def chain_hash(data: str, previous_hash: str, algorithm: str = "sha256") -> str:
    """Axiom X3 — hash(Record_n) = H(Record_n.data ∥ hash(Record_{n-1}))."""
    algorithm = algorithm if algorithm in CHECKSUM_ALGORITHMS else "sha256"
    return hashlib.new(algorithm,
                       f"{data}|{previous_hash}".encode("utf-8")).hexdigest()


# ══════════════════════════════════════════════════════════════════════════════
# F — the IPP Json File (declarative side, §7.2)
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class Port:
    """A Port Π := Φ × A × T (Definition 2, §7.2.3).

    Three orthogonal factors (Invariant I7):
      • core_flow      — Λ1 Payload, Λ2 Metadata, Λ3 Control/Status
      • accommodation  — Λ4 Routing/Addressing, Λ7 Policies/QoS
      • template       — Λ6 Schema/Template
    """

    core_flow: dict[str, Any] = field(default_factory=dict)
    accommodation: dict[str, Any] = field(default_factory=dict)
    template: dict[str, Any] = field(default_factory=dict)

    @property
    def payload(self) -> dict[str, Any]:
        """Λ1 — the information payload contract."""
        return self.core_flow.get("payload", {})

    @property
    def metadata(self) -> dict[str, Any]:
        """Λ2 — format descriptors."""
        return self.core_flow.get("metadata", {})

    @property
    def control_status(self) -> dict[str, Any]:
        """Λ3 — coordination state schema."""
        return self.core_flow.get("control_status", {})

    @property
    def routing(self) -> dict[str, Any]:
        """Λ4 — identity/routing/addressing."""
        return self.accommodation.get("routing_addressing", {})

    @property
    def policies(self) -> dict[str, Any]:
        """Λ7 — policies/QoS."""
        return self.accommodation.get("policies_qos", {})

    @property
    def schema(self) -> dict[str, Any]:
        """Λ6 — the structural contract (draft-07 style)."""
        return self.template.get("schema", {})

    def to_dict(self) -> dict[str, Any]:
        return {"core_flow": copy.deepcopy(self.core_flow),
                "accommodation": copy.deepcopy(self.accommodation),
                "template": copy.deepcopy(self.template)}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Port":
        d = d or {}
        return cls(core_flow=d.get("core_flow", {}),
                   accommodation=d.get("accommodation", {}),
                   template=d.get("template", {}))


@dataclass
class ProcessSpec:
    """ω_decl.process — the core process declaration."""

    type: str = ""
    description: str = ""
    implementation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "description": self.description,
                "implementation": self.implementation}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ProcessSpec":
        d = d or {}
        return cls(type=d.get("type", ""),
                   description=d.get("description", ""),
                   implementation=d.get("implementation", ""))


@dataclass
class IPPObjectDeclaration:
    """ω_decl — the IPP Object Declaration (§7.2.1)."""

    input: Port = field(default_factory=Port)
    process: ProcessSpec = field(default_factory=ProcessSpec)
    output: Port = field(default_factory=Port)

    def to_dict(self) -> dict[str, Any]:
        return {"input": self.input.to_dict(),
                "process": self.process.to_dict(),
                "output": self.output.to_dict()}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "IPPObjectDeclaration":
        d = d or {}
        return cls(input=Port.from_dict(d.get("input")),
                   process=ProcessSpec.from_dict(d.get("process")),
                   output=Port.from_dict(d.get("output")))


@dataclass
class IntegritySpec:
    """ξ_decl.integrity — the Integrity guard ι (§7.5.2)."""

    checksum_algorithm: str = "sha256"
    signature_required: bool = False
    verification_endpoint: Optional[str] = None
    payload_validation_schema: Optional[dict[str, Any]] = None

    def to_dict(self) -> dict[str, Any]:
        return {"checksum_algorithm": self.checksum_algorithm,
                "signature_required": self.signature_required,
                "verification_endpoint": self.verification_endpoint,
                "payload_validation_schema":
                    copy.deepcopy(self.payload_validation_schema)}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "IntegritySpec":
        d = d or {}
        return cls(checksum_algorithm=d.get("checksum_algorithm", "sha256"),
                   signature_required=bool(d.get("signature_required", False)),
                   verification_endpoint=d.get("verification_endpoint"),
                   payload_validation_schema=d.get("payload_validation_schema"))


@dataclass
class RetryPolicy:
    """ξ_decl.policy.retry_policy."""

    max_retries: int = 1
    backoff_strategy: str = "exponential"

    def to_dict(self) -> dict[str, Any]:
        return {"max_retries": self.max_retries,
                "backoff_strategy": self.backoff_strategy}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "RetryPolicy":
        d = d or {}
        return cls(max_retries=int(d.get("max_retries", 1)),
                   backoff_strategy=d.get("backoff_strategy", "exponential"))


@dataclass
class PolicySpec:
    """ξ_decl.policy — the Policy guard π (§7.5.2)."""

    max_cost_per_call_usd: float = 0.0
    max_latency_ms: int = 30000
    rate_limit_rps: int = 0
    security_clearance: str = "internal"
    retry_policy: RetryPolicy = field(default_factory=RetryPolicy)

    def to_dict(self) -> dict[str, Any]:
        return {"max_cost_per_call_usd": self.max_cost_per_call_usd,
                "max_latency_ms": self.max_latency_ms,
                "rate_limit_rps": self.rate_limit_rps,
                "security_clearance": self.security_clearance,
                "retry_policy": self.retry_policy.to_dict()}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "PolicySpec":
        d = d or {}
        return cls(max_cost_per_call_usd=float(d.get("max_cost_per_call_usd", 0.0)),
                   max_latency_ms=int(d.get("max_latency_ms", 30000)),
                   rate_limit_rps=int(d.get("rate_limit_rps", 0)),
                   security_clearance=d.get("security_clearance", "internal"),
                   retry_policy=RetryPolicy.from_dict(d.get("retry_policy")))


@dataclass
class ProvenanceSpec:
    """ξ_decl.provenance — the Provenance recorder ρ (§7.5.2)."""

    audit_level: str = "full"
    log_endpoint: str = ""
    chain_of_custody: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {"audit_level": self.audit_level,
                "log_endpoint": self.log_endpoint,
                "chain_of_custody": self.chain_of_custody}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ProvenanceSpec":
        d = d or {}
        return cls(audit_level=d.get("audit_level", "full"),
                   log_endpoint=d.get("log_endpoint", ""),
                   chain_of_custody=bool(d.get("chain_of_custody", True)))


@dataclass
class CircuitBreakerSpec:
    """ξ_decl.error_handling.circuit_breaker."""

    failure_threshold: int = 5
    recovery_timeout_ms: int = 30000

    def to_dict(self) -> dict[str, Any]:
        return {"failure_threshold": self.failure_threshold,
                "recovery_timeout_ms": self.recovery_timeout_ms}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CircuitBreakerSpec":
        d = d or {}
        return cls(failure_threshold=int(d.get("failure_threshold", 5)),
                   recovery_timeout_ms=int(d.get("recovery_timeout_ms", 30000)))


@dataclass
class EscalationPolicy:
    """ξ_decl.error_handling.escalation_policy."""

    max_escalation_depth: int = 1
    escalation_delay_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"max_escalation_depth": self.max_escalation_depth,
                "escalation_delay_ms": self.escalation_delay_ms}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "EscalationPolicy":
        d = d or {}
        return cls(max_escalation_depth=int(d.get("max_escalation_depth", 1)),
                   escalation_delay_ms=int(d.get("escalation_delay_ms", 0)))


@dataclass
class ErrorHandlingSpec:
    """ξ_decl.error_handling — the Error handler ε (§7.5.2)."""

    fallback_nodes: list[str] = field(default_factory=list)
    circuit_breaker: CircuitBreakerSpec = field(default_factory=CircuitBreakerSpec)
    escalation_policy: EscalationPolicy = field(default_factory=EscalationPolicy)

    def to_dict(self) -> dict[str, Any]:
        return {"fallback_nodes": list(self.fallback_nodes),
                "circuit_breaker": self.circuit_breaker.to_dict(),
                "escalation_policy": self.escalation_policy.to_dict()}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ErrorHandlingSpec":
        d = d or {}
        return cls(fallback_nodes=list(d.get("fallback_nodes", [])),
                   circuit_breaker=CircuitBreakerSpec.from_dict(
                       d.get("circuit_breaker")),
                   escalation_policy=EscalationPolicy.from_dict(
                       d.get("escalation_policy")))


@dataclass
class EdgeCountRange:
    """Edge-count range [min, max] carried by an edge class (§2.3)."""

    min: int = 0
    max: int = 16

    def to_dict(self) -> dict[str, Any]:
        return {"min": self.min, "max": self.max}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "EdgeCountRange":
        d = d or {}
        return cls(min=int(d.get("min", 0)), max=int(d.get("max", 16)))


@dataclass
class UpstreamEdgeClass:
    """An admissible upstream edge class (C_U element, Definition 11)."""

    node_class: str = "any"
    output_logical_type: str = "any"
    edge_count_range: EdgeCountRange = field(default_factory=EdgeCountRange)
    compatibility: str = "any"          # exact | convertible | any

    def to_dict(self) -> dict[str, Any]:
        return {"node_class": self.node_class,
                "output_logical_type": self.output_logical_type,
                "edge_count_range": self.edge_count_range.to_dict(),
                "compatibility": self.compatibility}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "UpstreamEdgeClass":
        d = d or {}
        return cls(node_class=d.get("node_class", "any"),
                   output_logical_type=d.get("output_logical_type", "any"),
                   edge_count_range=EdgeCountRange.from_dict(
                       d.get("edge_count_range")),
                   compatibility=d.get("compatibility", "any"))


@dataclass
class DownstreamEdgeClass:
    """An admissible downstream edge class (C_D element, Definition 11)."""

    node_class: str = "any"
    input_logical_type: str = "any"
    edge_count_range: EdgeCountRange = field(default_factory=EdgeCountRange)
    compatibility: str = "any"          # exact | convertible | any

    def to_dict(self) -> dict[str, Any]:
        return {"node_class": self.node_class,
                "input_logical_type": self.input_logical_type,
                "edge_count_range": self.edge_count_range.to_dict(),
                "compatibility": self.compatibility}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "DownstreamEdgeClass":
        d = d or {}
        return cls(node_class=d.get("node_class", "any"),
                   input_logical_type=d.get("input_logical_type", "any"),
                   edge_count_range=EdgeCountRange.from_dict(
                       d.get("edge_count_range")),
                   compatibility=d.get("compatibility", "any"))


@dataclass
class ConstraintEnvelope:
    """C — the constraint envelope (Definition 11, §2.3)."""

    max_parallel_edges: int = 1
    acknowledgment: str = "optional"            # optional | required | unsupported
    backpressure_modes: list[str] = field(
        default_factory=lambda: ["buffer", "block"])
    resolution_policy: str = "constructor_resolved"
    #   constructor_resolved | supervisor_guided | open

    def to_dict(self) -> dict[str, Any]:
        return {"max_parallel_edges": self.max_parallel_edges,
                "acknowledgment": self.acknowledgment,
                "backpressure_modes": list(self.backpressure_modes),
                "resolution_policy": self.resolution_policy}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ConstraintEnvelope":
        d = d or {}
        return cls(
            max_parallel_edges=int(d.get("max_parallel_edges", 1)),
            acknowledgment=d.get("acknowledgment", "optional"),
            backpressure_modes=list(d.get("backpressure_modes",
                                          ["buffer", "block"])),
            resolution_policy=d.get("resolution_policy",
                                    "constructor_resolved"))


@dataclass
class EdgeCapabilitySpace:
    """K_τ := (C_U, C_D, R, C) — the edge capability space (Definition 11).

    Declared in ξ_decl.edge_capabilities. This is the space of POSSIBLE
    edges — Invariant I9 forbids any concrete wiring here. The realized
    topology τ* is resolved by Γ at construction (Invariant I10) and
    built into Ξ (Axiom X5/X6).
    """

    upstream_compatible: list[UpstreamEdgeClass] = field(default_factory=list)
    downstream_compatible: list[DownstreamEdgeClass] = field(default_factory=list)
    routing_modes: list[str] = field(
        default_factory=lambda: ["unicast", "multicast"])
    constraint_envelope: ConstraintEnvelope = field(
        default_factory=ConstraintEnvelope)

    def to_dict(self) -> dict[str, Any]:
        return {"upstream_compatible":
                    [c.to_dict() for c in self.upstream_compatible],
                "downstream_compatible":
                    [c.to_dict() for c in self.downstream_compatible],
                "routing_modes": list(self.routing_modes),
                "constraint_envelope": self.constraint_envelope.to_dict()}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "EdgeCapabilitySpace":
        d = d or {}
        return cls(
            upstream_compatible=[UpstreamEdgeClass.from_dict(c)
                                 for c in d.get("upstream_compatible", [])],
            downstream_compatible=[DownstreamEdgeClass.from_dict(c)
                                   for c in d.get("downstream_compatible", [])],
            routing_modes=list(d.get("routing_modes",
                                     ["unicast", "multicast"])),
            constraint_envelope=ConstraintEnvelope.from_dict(
                d.get("constraint_envelope")))


@dataclass
class RealizedTopology:
    """τ* := (U*, D*, R*, C*, I^out, I^in) — the realized topology
    (Definition 14, v0.2.8 extended).

    The concrete wiring selected by Γ at construction time against the
    graph context 𝒢 (external components) plus the wired internal edges
    (I^out — outgoing, I^in — incoming, per channel). Built into Ξ as
    runtime state. NEVER serialized into any Json File (Invariants
    I9–I11): owned by Ξ, enforced at dispatch, mutable only through
    recall (external re-wiring §6.3; internal re-spec recall_internal).
    """

    upstream: list[str] = field(default_factory=list)      # U* — instantiated upstream partners
    downstream: list[str] = field(default_factory=list)    # D* — instantiated downstream partners
    routing_rules: dict[str, Any] = field(default_factory=dict)  # R* — concrete routing function
    edge_constraints: ConstraintEnvelope = field(default_factory=ConstraintEnvelope)  # C*
    resolved_at: str = field(default_factory=utcnow)
    resolution_policy: str = "constructor_resolved"
    graph_snapshot: dict[str, Any] = field(default_factory=dict)  # 𝒢 at resolution (audited)
    internal_out: list[dict[str, Any]] = field(default_factory=list)  # I^out ⊆ E_int
    internal_in: list[dict[str, Any]] = field(default_factory=list)   # I^in ⊆ E_int

    def to_dict(self) -> dict[str, Any]:
        return {"upstream": list(self.upstream),
                "downstream": list(self.downstream),
                "routing_rules": copy.deepcopy(self.routing_rules),
                "edge_constraints": self.edge_constraints.to_dict(),
                "resolved_at": self.resolved_at,
                "resolution_policy": self.resolution_policy,
                "graph_snapshot": copy.deepcopy(self.graph_snapshot),
                "internal_out": copy.deepcopy(self.internal_out),
                "internal_in": copy.deepcopy(self.internal_in)}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "RealizedTopology":
        d = d or {}
        return cls(
            upstream=list(d.get("upstream", [])),
            downstream=list(d.get("downstream", [])),
            routing_rules=copy.deepcopy(d.get("routing_rules", {})),
            edge_constraints=ConstraintEnvelope.from_dict(
                d.get("edge_constraints")),
            resolved_at=d.get("resolved_at", utcnow()),
            resolution_policy=d.get("resolution_policy",
                                    "constructor_resolved"),
            graph_snapshot=copy.deepcopy(d.get("graph_snapshot", {})),
            internal_out=copy.deepcopy(d.get("internal_out", [])),
            internal_in=copy.deepcopy(d.get("internal_in", [])))


@dataclass
class IPPExecutorDeclaration:
    """ξ_decl — the IPP Executor Declaration (§2.1, §9).

    v0.2.8: ``edge_topology`` (concrete wiring) is REPLACED by
    ``edge_capabilities`` (K_τ — the space of possible edges only).
    The concrete realized topology τ* is constructed state of Ξ.
    """

    integrity: IntegritySpec = field(default_factory=IntegritySpec)
    policy: PolicySpec = field(default_factory=PolicySpec)
    provenance: ProvenanceSpec = field(default_factory=ProvenanceSpec)
    error_handling: ErrorHandlingSpec = field(default_factory=ErrorHandlingSpec)
    edge_capabilities: EdgeCapabilitySpace = field(default_factory=EdgeCapabilitySpace)

    def to_dict(self) -> dict[str, Any]:
        return {"integrity": self.integrity.to_dict(),
                "policy": self.policy.to_dict(),
                "provenance": self.provenance.to_dict(),
                "error_handling": self.error_handling.to_dict(),
                "edge_capabilities": self.edge_capabilities.to_dict()}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "IPPExecutorDeclaration":
        d = d or {}
        return cls(integrity=IntegritySpec.from_dict(d.get("integrity")),
                   policy=PolicySpec.from_dict(d.get("policy")),
                   provenance=ProvenanceSpec.from_dict(d.get("provenance")),
                   error_handling=ErrorHandlingSpec.from_dict(
                       d.get("error_handling")),
                   edge_capabilities=EdgeCapabilitySpace.from_dict(
                       d.get("edge_capabilities")))


@dataclass
class InternalEdge:
    """e_int := (s, t, μ, θ) — an internal edge (Definition 17, §1.3).

    Routes data from the output port of one channel to the input port
    of another channel within the same node. Declared directly in
    F.internal_topology (part of the node's design — Theorem 6), wired
    into each executor's routing table by Γ at construction (Step 6).
    """

    from_channel_id: str = ""
    from_port: str = "output"               # must be "output" (R1)
    to_channel_id: str = ""
    to_port: str = "input"                  # must be "input" (R1)
    mode: str = "blocking"                  # blocking | non_blocking | callback
    timeout_ms: int = 0                     # θ — enforced only when blocking
    edge_id: str = ""                       # stable identity (provenance, X9)

    def __post_init__(self) -> None:
        if not self.edge_id:
            self.edge_id = new_id("int_edge")

    @property
    def source(self) -> tuple[str, str]:
        return (self.from_channel_id, self.from_port)

    @property
    def target(self) -> tuple[str, str]:
        return (self.to_channel_id, self.to_port)

    def to_dict(self) -> dict[str, Any]:
        return {"from": {"channel_id": self.from_channel_id,
                         "port": self.from_port},
                "to": {"channel_id": self.to_channel_id,
                       "port": self.to_port},
                "mode": self.mode,
                "timeout_ms": self.timeout_ms,
                "edge_id": self.edge_id}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "InternalEdge":
        d = d or {}
        frm = d.get("from") or {}
        to = d.get("to") or {}
        return cls(from_channel_id=frm.get("channel_id", ""),
                   from_port=frm.get("port", "output"),
                   to_channel_id=to.get("channel_id", ""),
                   to_port=to.get("port", "input"),
                   mode=d.get("mode", "blocking"),
                   timeout_ms=int(d.get("timeout_ms", 0) or 0),
                   edge_id=d.get("edge_id", ""))


@dataclass
class InternalTopology:
    """E_int — the set of internal edges (§2.5, Definition 19).

    The internal topology is the directed graph G_int = (V_int, E_int)
    over port-level vertices (channel_id, port). Must be a DAG
    (Invariant I15) — the Constructor rejects structural cycles.
    """

    edges: list[InternalEdge] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.edges

    def to_dict(self) -> dict[str, Any]:
        return {"edges": [e.to_dict() for e in self.edges]}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "InternalTopology":
        d = d or {}
        return cls(edges=[InternalEdge.from_dict(e)
                          for e in d.get("edges", [])])


@dataclass
class ChannelDeclaration:
    """channel ::= { channel_id, ipp_object, ipp_executor } (§2.1)."""

    channel_id: str = "default"
    ipp_object: IPPObjectDeclaration = field(default_factory=IPPObjectDeclaration)
    ipp_executor: IPPExecutorDeclaration = field(default_factory=IPPExecutorDeclaration)

    def to_dict(self) -> dict[str, Any]:
        return {"channel_id": self.channel_id,
                "ipp_object": self.ipp_object.to_dict(),
                "ipp_executor": self.ipp_executor.to_dict()}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ChannelDeclaration":
        d = d or {}
        return cls(channel_id=d.get("channel_id", "default"),
                   ipp_object=IPPObjectDeclaration.from_dict(
                       d.get("ipp_object")),
                   ipp_executor=IPPExecutorDeclaration.from_dict(
                       d.get("ipp_executor")))


@dataclass
class IPPDefinition:
    """F — the complete IPP Json File (§7.2.1, §9).

    v0.2.8: F declares ``channels`` (n ≥ 1, each with a unique
    channel_id and its own (ipp_object, ipp_executor) pair) and an
    optional ``internal_topology``. Legacy single-pair files migrate
    to a single-element channels array with channel_id "default"
    (§2.1 Migration).
    """

    node_id: str = ""
    channels: list[ChannelDeclaration] = field(default_factory=list)
    internal_topology: InternalTopology = field(default_factory=InternalTopology)
    schema_uri: str = IPP_SCHEMA_URI
    ipp_version: str = IPP_VERSION

    # ── Channel accessors ───────────────────────────────────────────────

    @property
    def channel_ids(self) -> list[str]:
        return [c.channel_id for c in self.channels]

    def channel(self, channel_id: str) -> ChannelDeclaration:
        """The channel declaration for ``channel_id``."""
        for c in self.channels:
            if c.channel_id == channel_id:
                return c
        raise KeyError(f"no channel {channel_id!r} in node {self.node_id!r} "
                       f"(channels: {self.channel_ids})")

    def has_channel(self, channel_id: str) -> bool:
        return any(c.channel_id == channel_id for c in self.channels)

    @property
    def default_channel(self) -> ChannelDeclaration:
        """The default (first) channel — the v0.2.8 single-pair case."""
        if not self.channels:
            return ChannelDeclaration()
        for c in self.channels:
            if c.channel_id == "default":
                return c
        return self.channels[0]

    # ── Backward-compatible single-pair accessors (v0.2.8 semantics) ────

    @property
    def ipp_object(self) -> IPPObjectDeclaration:
        """ω_decl of the default channel (single-channel deployment)."""
        return self.default_channel.ipp_object

    @property
    def ipp_executor(self) -> IPPExecutorDeclaration:
        """ξ_decl of the default channel (single-channel deployment)."""
        return self.default_channel.ipp_executor

    @property
    def input_port(self) -> Port:
        return self.default_channel.ipp_object.input

    @property
    def output_port(self) -> Port:
        return self.default_channel.ipp_object.output

    @property
    def process(self) -> ProcessSpec:
        return self.default_channel.ipp_object.process

    @property
    def edge_capabilities(self) -> EdgeCapabilitySpace:
        """K_τ of the default channel — the declared space of possible
        edges (Invariant I9)."""
        return self.default_channel.ipp_executor.edge_capabilities

    def channel_edge_capabilities(self, channel_id: str) -> EdgeCapabilitySpace:
        """K_τ of a specific channel."""
        return self.channel(channel_id).ipp_executor.edge_capabilities

    # ── Serialization ───────────────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        """Serialize back to the raw JSON structure (deep-copied)."""
        result: dict[str, Any] = {
            "$schema": self.schema_uri,
            "ipp_version": self.ipp_version,
            "node_id": self.node_id,
            "channels": [c.to_dict() for c in self.channels],
        }
        if not self.internal_topology.empty:
            result["internal_topology"] = self.internal_topology.to_dict()
        return result

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "IPPDefinition":
        d = d or {}
        channels: list[ChannelDeclaration] = []
        raw_channels = d.get("channels")
        if raw_channels:
            channels = [ChannelDeclaration.from_dict(c)
                        for c in raw_channels]
        elif d.get("ipp_object") or d.get("ipp_executor"):
            # v0.2.8-and-earlier single-pair layout: wrap into a single
            # default channel (migration, §2.1).
            channels = [ChannelDeclaration(
                channel_id="default",
                ipp_object=IPPObjectDeclaration.from_dict(d.get("ipp_object")),
                ipp_executor=IPPExecutorDeclaration.from_dict(
                    d.get("ipp_executor")))]
        return cls(
            node_id=d.get("node_id", ""),
            channels=channels,
            internal_topology=InternalTopology.from_dict(
                d.get("internal_topology")),
            schema_uri=d.get("$schema", IPP_SCHEMA_URI),
            ipp_version=d.get("ipp_version", IPP_VERSION))


# ══════════════════════════════════════════════════════════════════════════════
# I — the IPP Interface (procedural side, §7.3)
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ExecutionContext:
    """Runtime context carried through the guardrail envelope.

    Mirrors Λ2 (metadata), Λ3 (control/status) and Λ4 (routing) at
    runtime — injected by the caller or by the upstream edge τ. Λ3
    carries ``source: "external" | "internal"`` provenance with the
    source qualifier ``source_channel_id`` (§2.2); Λ4 carries the
    destination channel ``channel_id`` (external or internal).
    """

    node_id: str = ""
    session_id: str = ""
    source: str = ""
    destination: str = ""
    clearance: str = "internal"
    generation: int = 0
    started_at: str = field(default_factory=utcnow)
    channel_id: str = "default"             # destination channel (Λ4)
    source_channel_id: str = ""             # internal source qualifier (Λ3)
    source_kind: str = "external"           # "external" | "internal" (Λ3)
    extras: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"node_id": self.node_id, "session_id": self.session_id,
                "source": self.source, "destination": self.destination,
                "clearance": self.clearance, "generation": self.generation,
                "started_at": self.started_at,
                "channel_id": self.channel_id,
                "source_channel_id": self.source_channel_id,
                "source_kind": self.source_kind,
                "extras": copy.deepcopy(self.extras)}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ExecutionContext":
        d = d or {}
        return cls(node_id=d.get("node_id", ""),
                   session_id=d.get("session_id", ""),
                   source=d.get("source", ""),
                   destination=d.get("destination", ""),
                   clearance=d.get("clearance", "internal"),
                   generation=int(d.get("generation", 0)),
                   started_at=d.get("started_at", utcnow()),
                   channel_id=d.get("channel_id", "default"),
                   source_channel_id=d.get("source_channel_id", ""),
                   source_kind=d.get("source_kind", "external"),
                   extras=copy.deepcopy(d.get("extras", {})))


@dataclass
class ExecutionRecord:
    """ρ — the provenance record; hash-chained, append-only (Axiom X3)."""

    record_id: str = field(default_factory=lambda: new_id("rec"))
    node_id: str = ""
    invocation_ts: str = field(default_factory=utcnow)
    operation: str = ""
    input_hash: str = ""
    output_checksum: str = ""
    checksum_algorithm: str = "sha256"
    previous_record_hash: str = ""
    record_hash: str = ""
    status: str = "success"
    duration_ms: float = 0.0
    context: dict[str, Any] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)
    fallback_used: bool = False
    fallback_path: list[str] = field(default_factory=list)
    escalated: bool = False
    error: str = ""
    error_code: str = ""
    upstream_node_id: str = ""
    channel_id: str = "default"
    internal_edges: list[dict[str, Any]] = field(default_factory=list)
    #   Axiom X9 — internal edge traversals: [{edge_id, timestamp,
    #   payload_hash, mode, status, duration_ms}] recorded on both
    #   the source and the target executor logs.

    # ── Sealing / hashing ────────────────────────────────────────────────

    def finalize(self, input_hash: str, output_checksum: str,
                 algorithm: str = "sha256") -> None:
        """Seal the record: embed checksums and compute the chain hash."""
        self.input_hash = input_hash
        self.output_checksum = output_checksum
        self.checksum_algorithm = algorithm
        self.record_hash = chain_hash(
            json.dumps(self._chain_data(), sort_keys=True, default=str),
            self.previous_record_hash, algorithm)

    def _chain_data(self) -> dict[str, Any]:
        """The immutable data covered by record_hash (Axiom X3)."""
        return {"record_id": self.record_id, "node_id": self.node_id,
                "invocation_ts": self.invocation_ts,
                "operation": self.operation, "input_hash": self.input_hash,
                "output_checksum": self.output_checksum,
                "checksum_algorithm": self.checksum_algorithm,
                "status": self.status, "duration_ms": self.duration_ms,
                "context": self.context, "events": self.events,
                "fallback_used": self.fallback_used,
                "fallback_path": self.fallback_path,
                "escalated": self.escalated, "error": self.error,
                "error_code": self.error_code,
                "upstream_node_id": self.upstream_node_id,
                "channel_id": self.channel_id,
                "internal_edges": self.internal_edges}

    def to_dict(self) -> dict[str, Any]:
        return {"record_id": self.record_id, "node_id": self.node_id,
                "invocation_ts": self.invocation_ts,
                "operation": self.operation, "input_hash": self.input_hash,
                "output_checksum": self.output_checksum,
                "checksum_algorithm": self.checksum_algorithm,
                "previous_record_hash": self.previous_record_hash,
                "record_hash": self.record_hash, "status": self.status,
                "duration_ms": self.duration_ms,
                "context": copy.deepcopy(self.context),
                "events": copy.deepcopy(self.events),
                "fallback_used": self.fallback_used,
                "fallback_path": list(self.fallback_path),
                "escalated": self.escalated, "error": self.error,
                "error_code": self.error_code,
                "upstream_node_id": self.upstream_node_id,
                "channel_id": self.channel_id,
                "internal_edges": copy.deepcopy(self.internal_edges)}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ExecutionRecord":
        d = d or {}
        return cls(record_id=d.get("record_id", ""),
                   node_id=d.get("node_id", ""),
                   invocation_ts=d.get("invocation_ts", ""),
                   operation=d.get("operation", ""),
                   input_hash=d.get("input_hash", ""),
                   output_checksum=d.get("output_checksum", ""),
                   checksum_algorithm=d.get("checksum_algorithm", "sha256"),
                   previous_record_hash=d.get("previous_record_hash", ""),
                   record_hash=d.get("record_hash", ""),
                   status=d.get("status", "success"),
                   duration_ms=float(d.get("duration_ms", 0.0)),
                   context=d.get("context", {}),
                   events=d.get("events", []),
                   fallback_used=bool(d.get("fallback_used", False)),
                   fallback_path=list(d.get("fallback_path", [])),
                   escalated=bool(d.get("escalated", False)),
                   error=d.get("error", ""),
                   error_code=d.get("error_code", ""),
                   upstream_node_id=d.get("upstream_node_id", ""),
                   channel_id=d.get("channel_id", "default"),
                   internal_edges=list(d.get("internal_edges", [])))


@dataclass
class GuardReport:
    """One step of the guardrail envelope — audit evidence (§7.5.5)."""

    stage: str = ""                  # integrity_pre | policy | execute |
                                     # integrity_post | provenance | topology |
                                     # error | escalation
    decision: str = ""               # accept | reject | allow | deny |
                                     # retry | fallback | escalate | dispatched
    detail: dict[str, Any] = field(default_factory=dict)
    error_code: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"stage": self.stage, "decision": self.decision,
                "detail": copy.deepcopy(self.detail),
                "error_code": self.error_code}


@dataclass
class PolicyReport:
    """π — the policy enforcement report (§7.5.6)."""

    allowed: bool = True
    checks: dict[str, Any] = field(default_factory=dict)
    error_code: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"allowed": self.allowed,
                "checks": copy.deepcopy(self.checks),
                "error_code": self.error_code}


@dataclass
class RoutingDecision:
    """τ — the edge dispatch decision (Definition 7, extended for
    internal edges: targets ⊆ D* ∪ I^out, per Definition 14)."""

    targets: list[str] = field(default_factory=list)
    strategy: str = "unicast"
    backpressure: str = "drop"
    acknowledgments: dict[str, bool] = field(default_factory=dict)
    internal_targets: list[dict[str, Any]] = field(default_factory=list)
    #   [{edge_id, to_channel_id, mode, status, duration_ms}]

    def to_dict(self) -> dict[str, Any]:
        return {"targets": list(self.targets), "strategy": self.strategy,
                "backpressure": self.backpressure,
                "acknowledgments": dict(self.acknowledgments),
                "internal_targets": copy.deepcopy(self.internal_targets)}


@dataclass
class ExecutionResult:
    """The guarded result of one envelope pass.

    Ξ : Ω × Payload × Context → GuardedOutput × ExecutionRecord (§7.5.1).
    """

    ok: bool = False
    output: Any = None
    record: ExecutionRecord = field(default_factory=ExecutionRecord)
    guards: list[GuardReport] = field(default_factory=list)
    policy: PolicyReport = field(default_factory=PolicyReport)
    routing: RoutingDecision = field(default_factory=RoutingDecision)
    status: str = "success"
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "output": self.output,
                "record": self.record.to_dict(),
                "guards": [g.to_dict() for g in self.guards],
                "policy": self.policy.to_dict(),
                "routing": self.routing.to_dict(),
                "status": self.status, "error": self.error}
