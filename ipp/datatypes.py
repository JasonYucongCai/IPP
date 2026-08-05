# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
ipp/datatypes.py — IPP v0.2.3 Core Type System

Formal datatypes for the Information Processing Protocol v0.2.3
(§7.2–§7.6 of the specification).

The protocol partitions into two orthogonal constituents (§7.1.1):

    F — IPP Json File   (declarative, static)   — one per node
    I — IPP Interface   (procedural, runtime)   — the peer triple
        I = { Γ (Constructor), Ω (Object), Ξ (Executor) }

The declarative side is mirrored by the ``IPPDefinition`` family of
dataclasses; the procedural side is mirrored by ``ExecutionContext``,
``ExecutionRecord``, ``GuardReport``, ``PolicyReport``,
``RoutingDecision`` and ``ExecutionResult``.

Layer-to-Port mapping (§7.2.3, Theorem 3):
    Λ_Ω = {Λ1..Λ4, Λ6}  → Port (core_flow / accommodation / template)
    Λ_Ξ = {Λ5, Λ7..Λ10} → IPPExecutorDeclaration (integrity / policy /
                           provenance / error_handling / edge_topology)
"""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

IPP_VERSION = "0.2.3"
IPP_SCHEMA_URI = "https://ipp-spec.org/v0.2.3/schema.json"

CHECKSUM_ALGORITHMS = ("sha256", "sha512", "blake3")
AUDIT_LEVELS = ("none", "summary", "full")
BACKPRESSURE_POLICIES = ("drop", "buffer", "block")
BACKOFF_STRATEGIES = ("constant", "exponential", "jitter")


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
class EdgeConstraints:
    """τ.C — edge constraints (Definition 7, §7.5.3)."""

    max_parallel_edges: int = 1
    require_acknowledgment: bool = False
    backpressure_policy: str = "drop"

    def to_dict(self) -> dict[str, Any]:
        return {"max_parallel_edges": self.max_parallel_edges,
                "require_acknowledgment": self.require_acknowledgment,
                "backpressure_policy": self.backpressure_policy}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "EdgeConstraints":
        d = d or {}
        return cls(max_parallel_edges=int(d.get("max_parallel_edges", 1)),
                   require_acknowledgment=bool(d.get("require_acknowledgment", False)),
                   backpressure_policy=d.get("backpressure_policy", "drop"))


@dataclass
class EdgeTopologySpec:
    """ξ_decl.edge_topology — τ := (U, D, R, C) (Definition 7, §7.5.3)."""

    upstream: list[str] = field(default_factory=list)
    downstream: list[str] = field(default_factory=list)
    routing_rules: dict[str, Any] = field(default_factory=dict)
    edge_constraints: EdgeConstraints = field(default_factory=EdgeConstraints)

    def to_dict(self) -> dict[str, Any]:
        return {"upstream": list(self.upstream),
                "downstream": list(self.downstream),
                "routing_rules": copy.deepcopy(self.routing_rules),
                "edge_constraints": self.edge_constraints.to_dict()}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "EdgeTopologySpec":
        d = d or {}
        return cls(upstream=list(d.get("upstream", [])),
                   downstream=list(d.get("downstream", [])),
                   routing_rules=copy.deepcopy(d.get("routing_rules", {})),
                   edge_constraints=EdgeConstraints.from_dict(
                       d.get("edge_constraints")))


@dataclass
class IPPExecutorDeclaration:
    """ξ_decl — the IPP Executor Declaration (§7.2.1, §7.9).

    Replaces v0.2.2's ``constructor_declaration``: Ξ is elevated from an
    artifact of Γ to a first-class specification (§7.2.2). The
    ``edge_topology`` block (τ) is novel to v0.2.3.
    """

    integrity: IntegritySpec = field(default_factory=IntegritySpec)
    policy: PolicySpec = field(default_factory=PolicySpec)
    provenance: ProvenanceSpec = field(default_factory=ProvenanceSpec)
    error_handling: ErrorHandlingSpec = field(default_factory=ErrorHandlingSpec)
    edge_topology: EdgeTopologySpec = field(default_factory=EdgeTopologySpec)

    def to_dict(self) -> dict[str, Any]:
        return {"integrity": self.integrity.to_dict(),
                "policy": self.policy.to_dict(),
                "provenance": self.provenance.to_dict(),
                "error_handling": self.error_handling.to_dict(),
                "edge_topology": self.edge_topology.to_dict()}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "IPPExecutorDeclaration":
        d = d or {}
        return cls(integrity=IntegritySpec.from_dict(d.get("integrity")),
                   policy=PolicySpec.from_dict(d.get("policy")),
                   provenance=ProvenanceSpec.from_dict(d.get("provenance")),
                   error_handling=ErrorHandlingSpec.from_dict(
                       d.get("error_handling")),
                   edge_topology=EdgeTopologySpec.from_dict(
                       d.get("edge_topology")))


@dataclass
class IPPDefinition:
    """F — the complete IPP Json File (§7.2.1)."""

    node_id: str = ""
    ipp_object: IPPObjectDeclaration = field(default_factory=IPPObjectDeclaration)
    ipp_executor: IPPExecutorDeclaration = field(default_factory=IPPExecutorDeclaration)
    schema_uri: str = IPP_SCHEMA_URI
    ipp_version: str = IPP_VERSION

    @property
    def input_port(self) -> Port:
        return self.ipp_object.input

    @property
    def output_port(self) -> Port:
        return self.ipp_object.output

    @property
    def process(self) -> ProcessSpec:
        return self.ipp_object.process

    @property
    def edge_topology(self) -> EdgeTopologySpec:
        return self.ipp_executor.edge_topology

    def to_dict(self) -> dict[str, Any]:
        """Serialize back to the raw JSON structure (deep-copied)."""
        return {"$schema": self.schema_uri,
                "ipp_version": self.ipp_version,
                "node_id": self.node_id,
                "ipp_object": self.ipp_object.to_dict(),
                "ipp_executor": self.ipp_executor.to_dict()}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "IPPDefinition":
        d = d or {}
        return cls(
            node_id=d.get("node_id", ""),
            ipp_object=IPPObjectDeclaration.from_dict(d.get("ipp_object")),
            ipp_executor=IPPExecutorDeclaration.from_dict(d.get("ipp_executor")),
            schema_uri=d.get("$schema", IPP_SCHEMA_URI),
            ipp_version=d.get("ipp_version", IPP_VERSION))


# ══════════════════════════════════════════════════════════════════════════════
# I — the IPP Interface (procedural side, §7.3)
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ExecutionContext:
    """Runtime context carried through the guardrail envelope.

    Mirrors Λ2 (metadata) and Λ4 (routing) at runtime — injected by the
    caller or by the upstream edge τ.
    """

    node_id: str = ""
    session_id: str = ""
    source: str = ""
    destination: str = ""
    clearance: str = "internal"
    generation: int = 0
    started_at: str = field(default_factory=utcnow)
    extras: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"node_id": self.node_id, "session_id": self.session_id,
                "source": self.source, "destination": self.destination,
                "clearance": self.clearance, "generation": self.generation,
                "started_at": self.started_at,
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
                "upstream_node_id": self.upstream_node_id}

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
                "upstream_node_id": self.upstream_node_id}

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
                   upstream_node_id=d.get("upstream_node_id", ""))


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
    """τ — the edge dispatch decision (Definition 7)."""

    targets: list[str] = field(default_factory=list)
    strategy: str = "unicast"
    backpressure: str = "drop"
    acknowledgments: dict[str, bool] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"targets": list(self.targets), "strategy": self.strategy,
                "backpressure": self.backpressure,
                "acknowledgments": dict(self.acknowledgments)}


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
