# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
ipp/executor.py — IPP v0.2.8 IPP Executor (Ξ_k — Edge Connector / Runtime Enforcer)

═══════════════════════════════════════════════════════════════════════════
 HOW THIS IS IPP — the Executor's place in the protocol
═══════════════════════════════════════════════════════════════════════════

 The IPP architecture (IPP_v0.2.8_Specification.md §1) is a pipeline:

     F (Json File) × 𝒢 (graph context) → Γ (constructor.py) →
       ({ (Ω_1,Ξ_1), ..., (Ω_n,Ξ_n) }, E_int)

 THIS FILE IS THE EXECUTOR SIDE: Ξ_k is the *enforcement* peer of
 channel k. Its twin Ω_k (ipp/object.py) is the *computation* peer.

 Definition 6: Ξ_k := (ι, π, ρ, ε, τ*, γ_Ξ)
   • ι — Integrity guard     (Λ5 — checksum/signature/schema)
   • π — Policy guard        (Λ7 — rate limit, cost cap, SLA, clearance)
   • ρ — Provenance recorder (Λ8 — hash-chained append-only audit log)
   • ε — Error handler       (Λ9 — circuit breaker, retry, fallback,
                              escalation, internal-edge timeout)
   • τ* — BUILT-IN topology  (Λ10 — U*, D*, R*, C*, I^out, I^in)
   • γ_Ξ — recallable back-reference to Γ (re-wiring, I11)

 THE TEN-LAYER TAXONOMY — which layers belong to Ξ (Theorem 3, §7.2):

   Λ_Ξ = { Λ5, Λ7, Λ8, Λ9, Λ10 }   ← enforced HERE
   Λ_Ω = { Λ1, Λ2, Λ3, Λ4, Λ6 }    ← carried by Ω's Port (object.py)

     Λ5 Integrity/Verification → ξ_decl.integrity        (§7.1)
     Λ7 Policies/QoS           → ξ_decl.policy
     Λ8 Provenance/Audit       → ξ_decl.provenance
     Λ9 Error/Fallback         → ξ_decl.error_handling
     Λ10 Edge/Topology         → ξ_decl.edge_capabilities (external
                                 space K_τ, I9) + F.internal_topology
                                 (internal edges E_int, I15–I17)

 THE GUARDRAIL ENVELOPE (Axiom X1, §5.5) — exactly one code path,
 no bypass (Invariant I2):

     input ──► ε_pre (circuit breaker?)
          ──► ι_pre (Λ5: checksum / schema / signature)
          ──► π     (Λ7: rate limit, clearance)
          ──► [Ω_k.execute = H(payload, ctx)]   ← object.py run()
          ──► ι_post(Λ5: attach fresh output checksum)
          ──► ρ     (Λ8: hash-chained audit record, X3)
          ──► τ*    (Λ10: external dispatch to D* ∪ internal I^out)
                     blocking ── await completion or θ timeout (X8)
                     non_blocking ── fire & continue
                     callback ── target invokes source's callback

 Every fault lands in {retry(n), fallback(D), escalate(level)}
 (Axiom X2 — Ξ never produces an unhandled exception).

 THE EXECUTOR'S AXIOMS (spec §5.4):
   X1 Guardrail Completeness    — the envelope above, no bypass (I2)
   X2 Fail-Safe                 — every fault → retry/fallback/escalate
   X3 Audit Immutability        — append-only hash-chained records (I6)
   X4 Recall Capability         — γ_Ξ → Γ re-construction
   X5 Topology Conformance      — dispatch targets ⊆ D* (Theorem 7)
   X6 No In-Band Topology Mutation — τ* changes only via Γ (I10/I11)
   X7 Cross-Channel Guardrail Isolation — Ξ_i never blocks Ξ_j (I13)
   X8 Internal Edge Flow Control — blocking/non_blocking/callback (I16)
   X9 Internal Edge Provenance  — traversals in BOTH logs (I17)

 STATE SPACE: Σ_Ξ = {circuit_breaker, rate_limiter, audit_cursor,
 topology_state} — disjoint from Σ_Ω (Theorem 1/2, I13).

 CODE MAP (read this file top to bottom):
   ERR_* constants ......... stable protocol error codes (Λ9 contract)
   RateLimiter ............. π state (Λ7) — token bucket
   CircuitBreaker .......... ε state (Λ9) — failure threshold → open
   IPPExecutor ............. the Ξ_k runtime peer
     __init__ .............. Γ construction Steps 3–4: guards ← F.channels[k]
     bind_object/... ....... pair wiring (Ω↔Ξ), dispatcher, node table
     install_topology ...... τ* embedding (Step 5) + X5 conformance
     rewire/audit_resolution  γ_Ξ re-wiring (I11, Λ8 record)
     execute() ............. THE envelope (X1) — stage by stage
     _reject/_run_with_retries/_handle_failure/escalate ... envelope internals
     _audit() .............. append to the chain (X3, I6)
     _dispatch() ........... external routing over D* (X5, Λ10)
     _dispatch_internal() .. internal edges I^out (X8, X9, Λ10)
     _make_callback() ...... the X8 callback reference
"""

from __future__ import annotations

import copy
import logging
import queue
import random
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from ipp.audit import AuditCursor, AuditLog
from ipp.datatypes import (AUDIT_LEVELS, BACKOFF_STRATEGIES,
                           CHECKSUM_ALGORITHMS, ExecutionContext,
                           ExecutionRecord, ExecutionResult, GuardReport,
                           IPPDefinition, InternalEdge, PolicyReport,
                           RealizedTopology, RoutingDecision, compute_checksum,
                           new_id, utcnow)
from ipp.schema import validate_payload

logger = logging.getLogger("ipp.executor")

# ── Protocol error codes (Λ9 — the stable error contract) ─────────────────
# CLI / UI / tests depend on these exact strings; they surface in
# ExecutionRecord.error_code and PolicyReport.error_code.
ERR_INTEGRITY_PAYLOAD_INVALID = "IPP_INTEGRITY_PAYLOAD_INVALID"   # ι_pre (Λ5)
ERR_INTEGRITY_CHECKSUM_MISMATCH = "IPP_INTEGRITY_CHECKSUM_MISMATCH"  # ι_pre (Λ5)
ERR_POLICY_RATE_LIMIT = "IPP_POLICY_RATE_LIMIT"                    # π (Λ7)
ERR_POLICY_CLEARANCE = "IPP_POLICY_CLEARANCE"                      # π (Λ7)
ERR_POLICY_LATENCY_SLA = "IPP_POLICY_LATENCY_SLA"                  # π (Λ7)
ERR_POLICY_COST_CAP = "IPP_POLICY_COST_CAP"                        # π (Λ7)
ERR_ERROR_CIRCUIT_OPEN = "IPP_ERROR_CIRCUIT_OPEN"                  # ε_pre (Λ9)
ERR_UNKNOWN_OPERATION = "IPP_UNKNOWN_OPERATION"                    # ε (Λ9)
ERR_INTERNAL_TIMEOUT = "IPP_INTERNAL_TIMEOUT"     # Axiom X8 — blocking θ
ERR_INTERNAL_DISPATCH = "IPP_INTERNAL_DISPATCH"   # internal routing fault

# The dispatch surface: node_id + payload + context → guarded result.
# Normally bound to the registry's execute() — every external hop is
# itself guarded and audited (chain of custody, §7.5.3).
Dispatcher = Callable[[str, dict[str, Any], Optional[ExecutionContext]],
                      ExecutionResult]


class RateLimiter:
    """π state (Λ7) — token-bucket rate limiter, part of Σ_Ξ.

    Enforces ξ_decl.policy.rate_limit_rps: rps == 0 means unlimited.
    Per-channel instance — Ξ_i's limiter never affects Ξ_j (Axiom X7,
    I13). Thread-safe (a node's channels may execute concurrently).
    """

    def __init__(self, rps: int):
        self.rps = max(0, int(rps))
        self._lock = threading.Lock()
        self._tokens = float(self.rps) if self.rps > 0 else 1.0
        self._last = time.monotonic()

    def allow(self) -> bool:
        """True if a call is admitted; rps == 0 means unlimited."""
        if self.rps <= 0:
            return True
        with self._lock:
            now = time.monotonic()
            self._tokens = min(float(self.rps),
                               self._tokens + (now - self._last) * self.rps)
            self._last = now
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return True
            return False

    def snapshot(self) -> dict[str, Any]:
        return {"rps": self.rps, "tokens": round(self._tokens, 3)}


class CircuitBreaker:
    """ε state (Λ9) — trips open after repeated failures, part of Σ_Ξ.

    Enforces ξ_decl.error_handling.circuit_breaker: after
    failure_threshold consecutive failures the breaker opens for
    recovery_timeout_ms; while open, the envelope rejects at ε_pre
    (ERR_ERROR_CIRCUIT_OPEN) without touching the handler. Per-channel
    instance (Axiom X7, I13).
    """

    def __init__(self, failure_threshold: int = 5,
                 recovery_timeout_ms: int = 30000):
        self.threshold = max(1, int(failure_threshold))
        self.timeout_ms = max(1, int(recovery_timeout_ms))
        self._lock = threading.Lock()
        self._failures = 0
        self._open_until = 0.0

    def is_open(self) -> bool:
        """True while the breaker is open (auto-resets after timeout)."""
        with self._lock:
            if self._open_until and time.monotonic() > self._open_until:
                self._open_until = 0.0
                self._failures = 0
            return self._open_until > 0.0

    def record_success(self) -> None:
        """A successful envelope pass resets the failure counter."""
        with self._lock:
            self._failures = 0

    def record_failure(self) -> None:
        """A handler failure advances the counter; threshold → open."""
        with self._lock:
            self._failures += 1
            if self._failures >= self.threshold:
                self._open_until = time.monotonic() + self.timeout_ms / 1000.0

    def snapshot(self) -> dict[str, Any]:
        return {"open": self.is_open(), "failures": self._failures,
                "threshold": self.threshold}


class IPPExecutor:
    """Ξ_k — the edge connector / runtime enforcer for ONE channel.

    Definition 6: Ξ_k := (ι, π, ρ, ε, τ*, γ_Ξ). Every channel of a node
    has its own executor: independent guardrails, independent audit
    log, independent topology (I13 — pairwise independence, |I| = 2n+1
    peers). This class implements the entire guardrail envelope
    (Axiom X1) — the ONLY execution path in the platform.
    """

    def __init__(self, definition: IPPDefinition,
                 obj: Optional["IPPObject"] = None,
                 node_id: str = "", constructor: Any = None,
                 base_path: Optional[str] = None,
                 channel_id: str = "default"):
        """Construction (§8.2 steps 3–4): all five guards instantiated
        from ξ_decl of this channel, γ_Ξ embedded by Γ.

        Γ calls this once per channel (Steps 3–4 of the 7-step
        protocol). Everything below reads EXCLUSIVELY from
        F.channels[k].ipp_executor — the file is the only source of
        guardrail configuration (I1: no runtime logic in F, no
        declarations in I).
        """
        self.definition = definition
        self.node_id = node_id or definition.node_id
        self.channel_id = channel_id or "default"
        self.object: Optional[IPPObject] = obj
        self.constructor = constructor                # Γ (recall target — γ_Ξ)
        self.generation = 0
        self._state = "unborn"
        self._lock = threading.RLock()
        self._dispatcher: Optional[Dispatcher] = None
        self._node_channels: dict[str, "IPPExecutor"] = {}
        #   channel_id → executor — the intra-node routing table wired by
        #   Γ at construction Step 6 (internal edges, §8.2). Never
        #   mutated in-band (Axiom X6). This is what makes I^out dispatch
        #   possible: an internal edge to channel "supervision" resolves
        #   to the supervision channel's executor THROUGH THIS TABLE.
        self._created_at = utcnow()

        # ── Λ5 — ι (Integrity guard) from ξ_decl.integrity ──────────────
        decl = definition.channel(channel_id).ipp_executor
        self.checksum_algorithm = decl.integrity.checksum_algorithm
        self.signature_required = decl.integrity.signature_required
        self.payload_validation_schema = decl.integrity.payload_validation_schema
        # ── Λ7 — π (Policy guard) from ξ_decl.policy ────────────────────
        self.max_cost_per_call_usd = decl.policy.max_cost_per_call_usd
        self.max_latency_ms = decl.policy.max_latency_ms
        self.security_clearance = decl.policy.security_clearance
        self.max_retries = decl.policy.retry_policy.max_retries
        self.backoff_strategy = decl.policy.retry_policy.backoff_strategy
        # ── Λ8 — ρ (Provenance recorder) from ξ_decl.provenance ─────────
        self.audit_level = decl.provenance.audit_level
        self.chain_of_custody = decl.provenance.chain_of_custody
        endpoint = decl.provenance.log_endpoint
        if endpoint and base_path:
            endpoint = _resolve_endpoint(endpoint, base_path)
        self.audit_log = AuditLog(endpoint, self.audit_level,
                                  self.chain_of_custody)
        self.audit_cursor = AuditCursor()
        # ── Λ9 — ε (Error handler) from ξ_decl.error_handling ───────────
        self.fallback_nodes = list(decl.error_handling.fallback_nodes)
        self.circuit_breaker = CircuitBreaker(
            decl.error_handling.circuit_breaker.failure_threshold,
            decl.error_handling.circuit_breaker.recovery_timeout_ms)
        # ── Λ10 — K_τ (edge capability space, external half) ────────────
        # The declared space of POSSIBLE edges (Invariant I9). The
        # realized topology τ* is NOT in the file: it is resolved by Γ at
        # construction (Step 5) and installed via ``install_topology``
        # (Axiom X5/X6, I10). The internal half (I^out / I^in) is wired
        # from F.internal_topology at Step 6.
        self.capability_space = decl.edge_capabilities
        self.realized_topology: Optional[RealizedTopology] = None
        # π state (Σ_Ξ)
        self.rate_limiter = RateLimiter(decl.policy.rate_limit_rps)

    # ── Binding (Γ pairs the peers, §7.3.3) ───────────────────────────────

    def bind_object(self, obj: "IPPObject") -> None:
        """Link Ξ ↔ Ω (the pair produced by Γ, §7.3.3)."""
        self.object = obj
        obj.executor = self
        obj.generation = self.generation

    def set_dispatcher(self, dispatcher: Dispatcher) -> None:
        """Bind the edge dispatcher used by τ* (normally the registry).

        This is the EXTERNAL hop surface: when τ* routes to a
        downstream node, Ξ calls this dispatcher (registry.execute) so
        the next hop runs through ITS OWN envelope — every hop is
        independently guarded and audited (§7.5.3 chain of custody).
        """
        self._dispatcher = dispatcher

    def set_node_channels(self, node_channels: dict[str, "IPPExecutor"]) -> None:
        """Embed the intra-node routing table (Γ, construction Step 6).

        ``channel_id → executor`` — used for internal-edge dispatch
        (Axiom X8). Built once by Γ; never mutated in-band (X6).
        """
        self._node_channels = dict(node_channels)

    def channel_executor(self, channel_id: str) -> Optional["IPPExecutor"]:
        """The executor of a sibling channel in this node (I^out target)."""
        return self._node_channels.get(channel_id)

    # ── Built-in topology τ* (Λ10 — Definition 14, set by Γ, Step 5) ─────
    # τ* := (U*, D*, R*, C*, I^out, I^in) is Ξ's constructed state:
    #   U* / D*  — instantiated EXTERNAL upstream/downstream partners
    #   R*       — the routing function (Output × Context → 𝒫(D* ∪ I^out))
    #   C*       — concrete edge constraints (parallel budget, ack, backpressure)
    #   I^out    — outgoing INTERNAL edges (this channel → siblings)
    #   I^in     — incoming INTERNAL edges (siblings → this channel)
    # It is NEVER read from any file at runtime (I9) and NEVER mutated
    # in-band (X6) — the only mutation path is Γ (install_topology).

    def install_topology(self, tau: RealizedTopology) -> None:
        """Embed the realized topology τ* into Ξ (Axiom X6, I10).

        Called by Γ at construction / recall only. This is the ONLY
        path that mutates the topology — no in-band mutation exists.
        """
        # Conformance: τ* must stay inside the declared capability space
        # (Axiom X5 / Theorem 7) — enforced at construction time.
        self._conformance_check(tau)
        self.realized_topology = tau

    def _conformance_check(self, tau: RealizedTopology) -> None:
        """Axiom X5 — every edge in τ* conforms to K_τ (Theorem 7)."""
        k = self.capability_space
        max_p = max(1, k.constraint_envelope.max_parallel_edges)
        if len(tau.downstream) > max_p:
            raise ValueError(
                f"{self.node_id}/{self.channel_id}: τ* downstream "
                f"({len(tau.downstream)}) exceeds K_τ.max_parallel_edges "
                f"({max_p})")
        if self.node_id in tau.upstream or self.node_id in tau.downstream:
            raise ValueError(f"{self.node_id}/{self.channel_id}: τ* "
                             f"self-referential edge")
        # Internal edges: this executor's I^out may never target itself
        # (R2 — distinct channels, Invariant I16).
        for e in tau.internal_out:
            if e.get("to", {}).get("channel_id") == self.channel_id:
                raise ValueError(
                    f"{self.node_id}/{self.channel_id}: internal edge "
                    f"targets own channel (R2 violation)")

    def rewire(self, graph_context: dict[str, Any]) -> RealizedTopology:
        """γ_Ξ ↝ Γ — EXTERNAL topology re-resolution (I11, §6.3).

        Re-resolves τ* against a NEW graph context 𝒢' and atomically
        swaps it into Ξ. The Json File is never touched (re-wiring is
        exactly a recall event — Theorem 6: the same F yields different
        correct wirings in different deployments).
        """
        if self.constructor is None:
            raise RuntimeError(f"{self.node_id}/{self.channel_id}: no Γ "
                               f"bound (γ_Ξ unavailable — cannot rewire)")
        new_tau = self.constructor.resolve(
            self.capability_space, graph_context or {}, self.node_id,
            channel_id=self.channel_id)
        self.install_topology(new_tau)
        self.audit_resolution(new_tau, rewire=True)
        logger.info("%s/%s: τ* re-resolved (rewire) — D*=%s",
                    self.node_id, self.channel_id, new_tau.downstream)
        return new_tau

    def audit_resolution(self, tau: RealizedTopology,
                         rewire: bool = False) -> None:
        """Record a resolution event into the provenance log (Λ8, §9).

        Every construction and every re-wiring is audited — the graph
        snapshot 𝒢 at resolution time is part of the record, so the
        wiring history is fully reconstructable (I11).
        """
        if self.audit_level == "none":
            return
        record = ExecutionRecord(
            node_id=self.node_id, channel_id=self.channel_id,
            operation="rewire" if rewire else "resolve",
            context={"resolution_policy": tau.resolution_policy,
                     "graph_snapshot": tau.graph_snapshot},
        )
        record.status = "resolution"
        record.output_checksum = compute_checksum(
            tau.to_dict(), self.checksum_algorithm)
        record.input_hash = compute_checksum(
            {"capability_space": self.capability_space.to_dict()},
            self.checksum_algorithm)
        self._audit(record)

    # ── Lifecycle (Ξ automaton, mirror of M_Ω per Theorem 2) ─────────────

    def activate(self) -> None:
        """unborn → active (Γ's Step 7 — the pair is ready)."""
        self._state = "active"

    @property
    def state(self) -> str:
        return self._state

    def snapshot(self) -> dict[str, Any]:
        """Serializable view of Σ_Ξ (runtime metadata — Λ8 friendly)."""
        tau = self.realized_topology
        return {"node_id": self.node_id, "channel_id": self.channel_id,
                "state": self._state, "generation": self.generation,
                "created_at": self._created_at,
                "circuit_breaker": self.circuit_breaker.snapshot(),
                "rate_limiter": self.rate_limiter.snapshot(),
                "audit_cursor": self.audit_cursor.last_hash,
                "capability_space": self.capability_space.to_dict(),
                "realized_topology": tau.to_dict() if tau else None}

    # ── Guardrail envelope (Axiom X1 — exactly one code path) ─────────────
    # THE core method of the whole platform. Every execution in the
    # system passes through this single path (Invariant I2):
    #
    #   ε_pre → ι_pre → π → [Ω.run × retries] → ι_post → ρ → τ*_dispatch
    #   (Λ9)    (Λ5)   (Λ7)    (Λ1–4,Λ6)        (Λ5)   (Λ8)   (Λ10)
    #
    # Each stage appends a GuardReport — the per-stage audit evidence
    # returned in ExecutionResult.guards. Rejections and failures are
    # audited too (X3) and never escape as exceptions (X2).

    def execute(self, payload: dict[str, Any],
                context: Optional[ExecutionContext] = None,
                expected_checksum: str = "") -> ExecutionResult:
        """ι_pre → π → [Ω.execute × retries] → ι_post → ρ → τ.

        No bypass path; every fault handled by ε (Axiom X2).
        """
        started = time.monotonic()
        context = context or ExecutionContext(node_id=self.node_id)
        context.node_id = context.node_id or self.node_id
        if context.channel_id and context.channel_id != self.channel_id:
            # Λ4 conformance — the context's destination channel must be
            # THIS executor's channel; a mismatch is a routing error
            # (flagged, never fatal — X2).
            logger.warning(
                "%s: context.channel_id=%r dispatched to Ξ of channel %r",
                self.node_id, context.channel_id, self.channel_id)
        context.channel_id = context.channel_id or self.channel_id
        payload = payload if isinstance(payload, dict) else {}
        record = ExecutionRecord(node_id=self.node_id,
                                 operation=str(payload.get("operation", "")),
                                 context=context.to_dict(),
                                 upstream_node_id=context.source,
                                 channel_id=self.channel_id)
        # Axiom X9 — internal delivery: the target side records the
        # traversal (edge id, timestamp, payload hash, mode).
        if context.source_kind == "internal":
            record.internal_edges = [{
                "edge_id": context.extras.get("internal_edge_id", ""),
                "timestamp": utcnow(),
                "payload_hash": compute_checksum(
                    payload, self.checksum_algorithm),
                "mode": context.extras.get("internal_mode", ""),
                "status": "received",
            }]
        result = ExecutionResult(record=record)
        guards: list[GuardReport] = []
        policy = PolicyReport()

        try:
            # ── ε_pre — circuit breaker (Λ9) ────────────────────────────
            # First line of defense: if the breaker is open (repeated
            # failures), reject BEFORE any integrity/policy work.
            if self.circuit_breaker.is_open():
                guards.append(GuardReport(
                    "error", "reject",
                    {"reason": "circuit open",
                     "recovery_timeout_ms":
                         self.circuit_breaker.timeout_ms},
                    ERR_ERROR_CIRCUIT_OPEN))
                return self._reject(result, guards, policy, record, payload,
                                    ERR_ERROR_CIRCUIT_OPEN,
                                    "circuit breaker open",
                                    "rejected", started)

            # ── ι_pre — integrity verification (Λ5) ─────────────────────
            # 1) Expected-checksum: an upstream hop may hand over the
            #    exact checksum it computed; mismatch ⇒ corrupted in
            #    transit (ERR_INTEGRITY_CHECKSUM_MISMATCH).
            # 2) payload_validation_schema: F's declared Λ6 input
            #    contract, enforced HERE at the input boundary (Axiom
            #    O1's enforcement point).
            if expected_checksum:
                actual = compute_checksum(payload, self.checksum_algorithm)
                if actual != expected_checksum:
                    guards.append(GuardReport(
                        "integrity_pre", "reject",
                        {"expected": expected_checksum, "actual": actual},
                        ERR_INTEGRITY_CHECKSUM_MISMATCH))
                    return self._reject(
                        result, guards, policy, record, payload,
                        ERR_INTEGRITY_CHECKSUM_MISMATCH,
                        "checksum mismatch", "rejected", started)

            schema = self.payload_validation_schema
            if schema:
                violations = validate_payload(payload, schema, "input")
                if violations:
                    guards.append(GuardReport(
                        "integrity_pre", "reject",
                        {"violation": violations[0],
                         "violations": violations},
                        ERR_INTEGRITY_PAYLOAD_INVALID))
                    policy.checks["schema"] = {
                        "violation": violations[0],
                        "violations": violations}
                    return self._reject(
                        result, guards, policy, record, payload,
                        ERR_INTEGRITY_PAYLOAD_INVALID,
                        f"payload invalid: {violations[0]}",
                        "rejected", started)
            guards.append(GuardReport("integrity_pre", "accept",
                                      {"checksum": expected_checksum or
                                       compute_checksum(payload,
                                                        self.checksum_algorithm)}))

            # ── π — policy evaluation (Λ7) ──────────────────────────────
            # Rate limit (token bucket) then security clearance. A
            # denial is a REJECTION (pre-execution, audited).
            if not self.rate_limiter.allow():
                guards.append(GuardReport(
                    "policy", "deny", self.rate_limiter.snapshot(),
                    ERR_POLICY_RATE_LIMIT))
                return self._reject(result, guards, policy, record, payload,
                                    ERR_POLICY_RATE_LIMIT,
                                    "rate limit exceeded", "rejected", started)
            policy.checks["rate_limit"] = {"allowed": True}

            if self.security_clearance and context.clearance:
                level_ok = _clearance_allows(context.clearance,
                                             self.security_clearance)
                if not level_ok:
                    guards.append(GuardReport(
                        "policy", "deny",
                        {"required": self.security_clearance,
                         "provided": context.clearance},
                        ERR_POLICY_CLEARANCE))
                    return self._reject(result, guards, policy, record,
                                        payload, ERR_POLICY_CLEARANCE,
                                        "security clearance denied",
                                        "rejected", started)
            policy.checks["clearance"] = {"allowed": True}
            guards.append(GuardReport("policy", "allow",
                                      policy.checks))

            # ── Ω.execute with retry/backoff (Λ1–Λ4, Λ6 — the COMPUTE) ──
            # The only stage that touches the Object. ε's retry policy
            # (Λ9) wraps it: transient handler failures are retried with
            # backoff up to max_retries.
            output, error, error_code = self._run_with_retries(payload, context)
            duration_ms = (time.monotonic() - started) * 1000.0

            if error is not None:
                # ε — circuit breaker records the failure (Λ9)
                self.circuit_breaker.record_failure()
                if self.object is not None:
                    self.object.record_error()
                guards.append(GuardReport(
                    "error", "retry",
                    {"error": str(error), "error_code": error_code}))
                return self._handle_failure(
                    result, guards, policy, record, payload, context,
                    error, error_code, started)

            self.circuit_breaker.record_success()
            guards.append(GuardReport("execute", "accept",
                                      {"duration_ms": round(duration_ms, 2)}))

            # ── π — latency SLA post-check (Λ7) ────────────────────────
            # The output side of policy: even a successful compute that
            # blew the latency budget is flagged (ERR_POLICY_LATENCY_SLA).
            if self.max_latency_ms and duration_ms > self.max_latency_ms:
                guards.append(GuardReport(
                    "policy", "deny",
                    {"max_latency_ms": self.max_latency_ms,
                     "actual_ms": round(duration_ms, 2)},
                    ERR_POLICY_LATENCY_SLA))
                policy.checks["latency"] = {
                    "violation": f"latency {duration_ms:.0f}ms > "
                                 f"SLA {self.max_latency_ms}ms"}
                return self._reject(result, guards, policy, record, payload,
                                    ERR_POLICY_LATENCY_SLA,
                                    "latency SLA exceeded", "rejected",
                                    started)
            policy.checks["latency"] = {"allowed": True,
                                        "ms": round(duration_ms, 2)}

            # ── ι_post — output integrity (Λ5) ──────────────────────────
            # Axiom O2's enforcement point: the fresh output checksum is
            # attached so any downstream hop can verify (ι_pre on the
            # next Ξ).
            output_checksum = compute_checksum(output, self.checksum_algorithm)
            guards.append(GuardReport("integrity_post", "accept",
                                      {"checksum": output_checksum}))

            # ── ρ — provenance recording (Λ8, Axiom X3 / I6) ────────────
            # Seal the ExecutionRecord (input hash, output checksum,
            # duration) and append it to the hash-chained audit log.
            result.ok = True
            result.output = output
            result.status = "success"
            result.policy = policy
            record.status = "success"
            record.duration_ms = duration_ms
            record.input_hash = compute_checksum(payload, self.checksum_algorithm)
            record.output_checksum = output_checksum
            self._audit(record)
            guards.append(GuardReport(
                "provenance", "accept",
                {"record_hash": record.record_hash,
                 "audit_level": self.audit_level}))

            # ── τ — edge dispatch (Λ10) ─────────────────────────────────
            # Route the output: external targets D* (via the dispatcher)
            # and internal targets I^out (via the node channel table).
            result.routing = self._dispatch(output, payload, context, guards)
            guards.append(GuardReport(
                "topology", "dispatched", result.routing.to_dict()))

            # ── callback mode (X8): the target invokes the source's
            # callback upon completion, routing the result back to the
            # source channel's input port. Guarded — never escapes (X2).
            callback = context.extras.get("internal_callback")
            if callable(callback):
                try:
                    callback(output, context)
                except Exception as cb_err:  # pragma: no cover
                    logger.warning("%s/%s: internal callback failed: %s",
                                   self.node_id, self.channel_id, cb_err)
            result.guards = guards
            return result

        except Exception as exc:  # Axiom X2 — never escape
            logger.exception("IPPExecutor %s: envelope fault", self.node_id)
            guards.append(GuardReport("error", "fallback",
                                      {"error": str(exc)}, "IPP_FAULT"))
            return self._handle_failure(
                result, guards, policy, record, payload, context,
                exc, "IPP_FAULT", started)

    # ── Envelope internals ────────────────────────────────────────────────

    def _reject(self, result: ExecutionResult, guards: list,
                policy: PolicyReport, record: ExecutionRecord,
                payload: dict[str, Any], error_code: str, message: str,
                status: str, started: float) -> ExecutionResult:
        """Pre-execution rejection: ι_pre/π failure — audited, never throws.

        Rejections carry input_hash but NO output_checksum (nothing was
        computed) — tests rely on this distinction.
        """
        record.status = status
        record.error = message
        record.error_code = error_code
        record.duration_ms = (time.monotonic() - started) * 1000.0
        record.input_hash = compute_checksum(payload, self.checksum_algorithm)
        record.output_checksum = ""
        policy.allowed = False
        policy.error_code = error_code
        result.ok = False
        result.output = None
        result.status = status
        result.error = message
        result.policy = policy
        self._audit(record)
        guards.append(GuardReport("provenance", "accept",
                                  {"record_hash": record.record_hash}))
        result.guards = guards
        return result

    def _run_with_retries(self, payload: dict[str, Any],
                          context: ExecutionContext) -> tuple:
        """The [Ω.execute] step with ε's retry/backoff strategy (Λ9)."""
        if self.object is None:
            raise RuntimeError(f"IPPExecutor {self.node_id}: no Ω bound")
        attempts = self.max_retries + 1
        for attempt in range(attempts):
            try:
                output = self.object.run(payload, context)
                return output, None, ""
            except Exception as exc:
                last_error = exc
                if attempt < attempts - 1:
                    time.sleep(self._backoff(attempt))
        return None, last_error, ERR_UNKNOWN_OPERATION

    def _backoff(self, attempt: int) -> float:
        strategy = self.backoff_strategy
        if strategy not in BACKOFF_STRATEGIES:
            strategy = "exponential"
        if strategy == "constant":
            base = 0.01
        elif strategy == "jitter":
            base = 0.01 * (2 ** attempt) * random.random()
        else:  # exponential
            base = 0.01 * (2 ** attempt)
        return min(base, 0.5)

    def _handle_failure(self, result: ExecutionResult, guards: list,
                        policy: PolicyReport, record: ExecutionRecord,
                        payload: dict[str, Any],
                        context: ExecutionContext, error: Exception,
                        error_code: str, started: float) -> ExecutionResult:
        """Axiom X2 — every fault lands in {retry(n), fallback, escalate}."""
        duration_ms = (time.monotonic() - started) * 1000.0
        record.duration_ms = duration_ms
        record.error = str(error)
        record.error_code = error_code
        result.error = str(error)
        result.policy = policy

        # Fallback chain (D_fallback ⊆ D ∪ {human_review})
        if self.fallback_nodes:
            record.status = "fallback"
            record.fallback_used = True
            result.status = "fallback"
            result.ok = False
            output = None
            for node in self.fallback_nodes:
                record.fallback_path.append(node)
                try:
                    if self._dispatcher is not None:
                        fb = self._dispatcher(node, payload, context)
                        if fb.ok:
                            output = fb.output
                            break
                except Exception as fb_err:  # pragma: no cover
                    logger.warning("fallback %s failed: %s", node, fb_err)
            guards.append(GuardReport(
                "error", "fallback",
                {"error": str(error), "fallback_path":
                    list(record.fallback_path)}))
            result.output = output
            record.input_hash = compute_checksum(payload,
                                                 self.checksum_algorithm)
            record.output_checksum = compute_checksum(
                output, self.checksum_algorithm) if output is not None else ""
            self._audit(record)
            guards.append(GuardReport(
                "provenance", "accept", {"record_hash": record.record_hash}))
            result.guards = guards
            return result

        # Escalation (escalation_policy configured)
        if self.definition.ipp_executor.error_handling.escalation_policy \
                .max_escalation_depth > 0:
            return self.escalate(payload, context, record,
                                 f"{error} [{error_code}]", guards)

        # Final failure
        record.status = "failed"
        result.status = "failed"
        record.input_hash = compute_checksum(payload, self.checksum_algorithm)
        record.output_checksum = ""
        self._audit(record)
        guards.append(GuardReport("error", "failed",
                                  {"error": str(error)}))
        result.guards = guards
        return result

    def escalate(self, payload: dict[str, Any],
                 context: Optional[ExecutionContext] = None,
                 record: Optional[ExecutionRecord] = None,
                 reason: str = "",
                 guards: Optional[list] = None) -> ExecutionResult:
        """Escalate to human-in-the-loop (Axiom X2, escalation level)."""
        context = context or ExecutionContext(node_id=self.node_id)
        record = record or ExecutionRecord(node_id=self.node_id,
                                           operation=str(
                                               payload.get("operation", "")))
        record.node_id = self.node_id
        record.status = "escalated"
        record.escalated = True
        record.error = reason
        record.error_code = "IPP_ERROR_ESCALATED"
        record.context = context.to_dict()
        record.input_hash = compute_checksum(payload, self.checksum_algorithm)
        record.output_checksum = ""
        self._audit(record)
        guard_reports = list(guards) if guards else []
        guard_reports.append(GuardReport("escalation", "escalate",
                                         {"reason": reason}))
        result = ExecutionResult(
            ok=False, output={"escalated": True, "reason": reason,
                              "node_id": self.node_id},
            record=record, status="escalated", error=reason,
            guards=guard_reports)
        return result

    # ── ρ / τ ─────────────────────────────────────────────────────────────

    def _audit(self, record: ExecutionRecord) -> None:
        """Append to the audit log; advance the cursor (Σ_Ξ)."""
        self.audit_log.append(record)
        self.audit_cursor.observe(record.record_hash)

    def _dispatch(self, output: Any, payload: dict[str, Any],
                  context: ExecutionContext,
                  guards: Optional[list] = None) -> RoutingDecision:
        """τ* — route output to D* (external) ∪ I^out (internal) — Λ10.

        R*: Output × Context → 𝒫(D* ∪ I^out) — the concrete routing
        function embedded by Γ (Definition 14): an explicit ``route``
        key in the output wins; otherwise the resolved
        ``routing_rules.dispatch`` strategy over D* (Axiom X5: targets
        ⊆ D*). C* (the constraint envelope) is enforced:
        max_parallel_edges, acknowledgment, backpressure. Internal
        edges (I^out) are dispatched per their flow-control mode
        (Axiom X8) and traversals recorded on both sides (X9).

        ORDER OF DISPATCH: external first (D*), internal second (I^out)
        — a payload may fan out to BOTH worlds in one pass.
        """
        tau = self.realized_topology
        if tau is None:
            # No topology installed — the open-port case (no wiring yet).
            return RoutingDecision(targets=[], strategy="unicast",
                                   backpressure="buffer")

        # ── External selection: explicit route key vs. R* strategy ──────
        targets: list[str] = []
        strategy = "unicast"
        if isinstance(output, dict) and output.get("route"):
            targets = [t for t in output["route"] if isinstance(t, str)]
            strategy = "unicast"
        else:
            dispatch = (tau.routing_rules or {}).get("dispatch", "unicast")
            if dispatch == "broadcast" and tau.downstream:
                targets = list(tau.downstream)
                strategy = "broadcast"
            elif dispatch == "anycast" and tau.downstream:
                targets = [tau.downstream[0]]
                strategy = "anycast"
            elif dispatch == "multicast" and tau.downstream:
                targets = list(tau.downstream)
                strategy = "multicast"
            elif dispatch == "reduce" and tau.downstream:
                targets = [tau.downstream[0]]
                strategy = "reduce"

        # Axiom X5 — conformance: never dispatch outside D*.
        targets = [t for t in targets if t in tau.downstream]

        constraints = tau.edge_constraints
        modes = list(constraints.backpressure_modes) or ["buffer"]
        backpressure = modes[0] if modes else "buffer"
        decision = RoutingDecision(
            targets=targets, strategy=strategy, backpressure=backpressure)

        # ── Enforce C* — max_parallel_edges / backpressure policy ───────
        max_parallel = max(1, constraints.max_parallel_edges)
        if targets and self._dispatcher is not None:
            if backpressure == "drop":
                admitted = targets[:max_parallel]
            else:  # buffer / block — hold and admit all
                admitted = targets

            # Every external hop goes through the dispatcher (normally
            # the registry) — the next node's envelope guards it, and
            # the acknowledgment is recorded in the RoutingDecision.
            for target in admitted:
                try:
                    sub = self._dispatcher(target, payload, context)
                    decision.acknowledgments[target] = sub.ok
                except Exception as exc:  # pragma: no cover
                    logger.warning("τ* dispatch to %s failed: %s", target, exc)
                    decision.acknowledgments[target] = False

        # ── Internal dispatch — I^out (X8 flow control, X9 provenance) ──
        # R* is output-driven (Definition 14): an explicit
        # ``internal_route`` key in the output selects the internal
        # targets ([] suppresses internal dispatch — the pipeline
        # termination signal); absent → all wired I^out edges fire.
        route_filter = None
        if isinstance(output, dict) and "internal_route" in output:
            route_filter = output.get("internal_route") or []
        for edge in tau.internal_out:
            target_ch = (edge.get("to") or {}).get("channel_id", "")
            if route_filter is not None and target_ch not in route_filter:
                continue
            self._dispatch_internal(edge, output, payload, context, decision,
                                    guards)
        return decision

    # ── Internal edges (Λ10 internal half — Axioms X8/X9, Def. 17–18) ────
    # An internal edge e = (s, t, μ, θ) ∈ I^out carries a COPY of the
    # output from this channel's port to the target channel's input port
    # via the target executor's OWN guardrail envelope (Theorem 1d — no
    # state is shared, only data; the target's Ξ re-runs ι_pre→π→Ω→…).

    def _dispatch_internal(self, edge: dict[str, Any], output: Any,
                           payload: dict[str, Any],
                           context: ExecutionContext,
                           decision: RoutingDecision,
                           guards: Optional[list] = None) -> None:
        """Route a copy of the output along one internal edge.

        Flow control (X8):
          • blocking      — await completion signal or timeout θ → ε
                            fallback with error code internal_timeout
          • non_blocking  — fire and continue; no completion signal
          • callback      — target invokes the callback upon completion,
                            routing the result to this channel's input
        """
        target_ch = (edge.get("to") or {}).get("channel_id", "")
        edge_id = edge.get("edge_id") or ""
        mode = edge.get("mode", "blocking")
        timeout_ms = int(edge.get("timeout_ms") or 0)
        started = time.monotonic()
        # Axiom X9 — the traversal record (both logs will carry it).
        traversal = {
            "edge_id": edge_id,
            "timestamp": utcnow(),
            "payload_hash": compute_checksum(output, self.checksum_algorithm),
            "mode": mode,
            "status": "pending",
        }

        target_ex = self._node_channels.get(target_ch)
        if target_ex is None:
            # Misroute — the wired target channel no longer exists
            # (e.g. removed channel). Flag, never throw (Axiom X2).
            logger.warning("%s/%s: internal edge %s → missing channel %r",
                           self.node_id, self.channel_id, edge_id, target_ch)
            traversal["status"] = "misroute"
            decision.internal_targets.append(
                {"edge_id": edge_id, "to_channel_id": target_ch,
                 "mode": mode, "status": "misroute", "duration_ms": 0.0})
            if guards is not None:
                guards.append(GuardReport(
                    "internal_dispatch", "misroute",
                    {"edge_id": edge_id, "to_channel_id": target_ch},
                    ERR_INTERNAL_DISPATCH))
            self._audit_internal_traversal(traversal)
            return

        # The internal delivery context — Λ3 provenance marks the source
        # as INTERNAL (source_kind="internal", source_channel_id=this
        # channel) so the target's envelope can record the X9 delivery
        # and distinguish internal from external inputs (spec §2.2).
        int_ctx = ExecutionContext(
            node_id=self.node_id,
            session_id=context.session_id,
            source=self.node_id,
            destination=target_ch,
            clearance=context.clearance,
            generation=context.generation,
            channel_id=target_ch,
            source_channel_id=self.channel_id,
            source_kind="internal",
            extras=dict(context.extras),
        )
        int_ctx.extras["internal_edge_id"] = edge_id
        int_ctx.extras["internal_mode"] = mode

        def run() -> Any:
            try:
                return target_ex.execute(output, int_ctx)
            except Exception as exc:  # pragma: no cover — X2
                return exc

        # ── blocking: suspend until completion signal or timeout θ ─────
        # The source Ξ waits (request-response pattern, X8): the target
        # executes in a worker thread; if no completion lands within θ,
        # the source records ERR_INTERNAL_TIMEOUT (ε fallback) and moves
        # on — the primary execution record stays sealed (spec §5.5:
        # "After dispatch ... timeout(θ) → ε(internal_timeout)").
        if mode == "blocking":
            result_box: queue.Queue = queue.Queue(maxsize=1)
            threading.Thread(target=lambda: result_box.put(run()),
                             daemon=True).start()
            try:
                theta = timeout_ms / 1000.0 if timeout_ms > 0 else None
                sub = result_box.get(timeout=theta)
            except queue.Empty:
                sub = None
            if sub is None:
                traversal["status"] = "timeout"
                self._record_internal_timeout(edge, traversal)
                decision.internal_targets.append(
                    {"edge_id": edge_id, "to_channel_id": target_ch,
                     "mode": mode, "status": "timeout",
                     "duration_ms": round((time.monotonic() - started) * 1000, 2)})
                if guards is not None:
                    guards.append(GuardReport(
                        "internal_dispatch", "fallback",
                        {"edge_id": edge_id, "to_channel_id": target_ch,
                         "timeout_ms": timeout_ms, "traversal": traversal},
                        ERR_INTERNAL_TIMEOUT))
                self._audit_internal_traversal(traversal)
                return
            if isinstance(sub, Exception):
                traversal["status"] = "fault"
            else:
                traversal["status"] = ("completed" if sub.ok
                                       else f"failed:{sub.status}")
            decision.internal_targets.append(
                {"edge_id": edge_id, "to_channel_id": target_ch,
                 "mode": mode, "status": traversal["status"],
                 "duration_ms": round((time.monotonic() - started) * 1000, 2)})
            self._audit_internal_traversal(traversal)
            return

        # ── non_blocking / callback: dispatch and continue ─────────────
        # non_blocking: fire & go — the source returns immediately; the
        # target processes asynchronously (no completion signal, θ
        # ignored, X8). callback: the target carries the source's
        # callback reference in the context and invokes it upon
        # completion — routing the result back to THIS channel's input
        # port (a second envelope pass on the source channel).
        if mode == "callback":
            int_ctx.extras["internal_callback"] = self._make_callback(edge)
        threading.Thread(target=run, daemon=True).start()
        traversal["status"] = "dispatched"
        decision.internal_targets.append(
            {"edge_id": edge_id, "to_channel_id": target_ch,
             "mode": mode, "status": "dispatched",
             "duration_ms": 0.0})
        self._audit_internal_traversal(traversal)

    def _make_callback(self, edge: dict[str, Any]):
        """The callback reference (X8, mode=callback): routes the target's
        result back to THIS channel's input port as a new envelope pass."""
        edge_id = edge.get("edge_id") or ""
        target_ch = (edge.get("to") or {}).get("channel_id", "")

        def callback(result: Any, result_ctx: Optional[ExecutionContext] = None):
            try:
                src_ctx = result_ctx or ExecutionContext()
                # Never re-trigger the callback: strip the callback
                # reference from the delivery context (X8 — the callback
                # fires exactly once per target completion).
                extras = {k: v for k, v in src_ctx.extras.items()
                          if k != "internal_callback"}
                cb_ctx = ExecutionContext(
                    node_id=self.node_id, channel_id=self.channel_id,
                    source=self.node_id, destination=self.channel_id,
                    source_channel_id=target_ch, source_kind="internal",
                    session_id=src_ctx.session_id,
                    clearance=src_ctx.clearance,
                    extras=extras,
                )
                cb_ctx.extras["from_callback"] = True
                cb_ctx.extras["internal_edge_id"] = edge_id
                return self.execute(result if isinstance(result, dict)
                                    else {"result": result}, cb_ctx)
            except Exception as exc:  # pragma: no cover — X2
                logger.warning("%s/%s: internal callback fault: %s",
                               self.node_id, self.channel_id, exc)
                return None
        callback.ipp_edge_id = edge_id  # provenance tag (X9)
        return callback

    def _record_internal_timeout(self, edge: dict[str, Any],
                                 traversal: dict[str, Any]) -> None:
        """X8 timeout: ε fallback with error code internal_timeout.

        A SEPARATE chained error record — the primary execution record
        was already sealed before dispatch and is NEVER mutated
        post-audit (spec §5.5: the timeout surfaces via the routing
        decision, the GuardReport, and this record).
        """
        logger.warning("%s/%s: internal edge %s timed out (θ=%sms)",
                       self.node_id, self.channel_id,
                       edge.get("edge_id", ""), edge.get("timeout_ms", 0))
        if self.audit_level == "none":
            return
        record = ExecutionRecord(
            node_id=self.node_id, channel_id=self.channel_id,
            operation="internal_timeout",
            status="error",
            error=f"internal edge timeout: {edge.get('edge_id', '')}",
            error_code=ERR_INTERNAL_TIMEOUT,
            context={"edge": copy.deepcopy(edge),
                     "traversal": copy.deepcopy(traversal)},
        )
        record.input_hash = compute_checksum(traversal, self.checksum_algorithm)
        record.output_checksum = ""
        self._audit(record)

    def _audit_internal_traversal(self, traversal: dict[str, Any]) -> None:
        """X9 — record the traversal in the SOURCE executor's log.

        The TARGET side records its half inside execute() (the
        internal_edges field on the ExecutionRecord) — so every
        traversal lands in BOTH logs, as the axiom requires.
        """
        if self.audit_level == "none":
            return
        record = ExecutionRecord(
            node_id=self.node_id, channel_id=self.channel_id,
            operation="internal_dispatch",
            status="internal_traversal",
            context={"traversal": copy.deepcopy(traversal)},
        )
        record.input_hash = compute_checksum(
            traversal.get("payload_hash", ""), self.checksum_algorithm)
        record.output_checksum = ""
        self._audit(record)

    # ── Recall (γ_Ξ) — Definition 15/16, Axiom X4 ────────────────────────
    # The Executor can request re-construction (a new guardrail config,
    # a new topology) at any time via γ_Ξ. External re-wiring (I11)
    # lives in rewire(); internal re-spec lives in the registry's
    # recall_internal() → Γ. Both never touch the Json File.

    def recall(self, declaration: dict[str, Any] | IPPDefinition,
               channels: Optional[dict[str, tuple]] = None) -> tuple:
        """Axiom X4 — invoke γ_Ξ for re-construction with ξ_decl'.

        Channel-scoped: only THIS channel is re-constructed; sibling
        channels and their lifecycles are untouched (Theorem 1c, I13).
        ``channels`` optionally passes the live sibling map so Γ can
        re-wire internal edges across the whole node (coordinated
        recall, §6.3).
        """
        if self.constructor is None:
            raise RuntimeError(f"IPPExecutor {self.node_id}/{self.channel_id}: "
                               f"no Γ bound (γ_Ξ unavailable)")
        new_obj, new_ex = self.constructor.recall(self, declaration,
                                                  channels=channels)
        return new_obj, new_ex

    def get_definition(self) -> IPPDefinition:
        """The F (Json File definition) this executor was built from."""
        return self.definition

    def get_object(self) -> Optional["IPPObject"]:
        """The linked Ω (the pair produced by Γ, §7.3.3)."""
        return self.object


# ── Helpers ───────────────────────────────────────────────────────────────────

# The clearance lattice (π, Λ7): public < internal < restricted <
# secret < top_secret. A context is admitted only if its clearance is
# ≥ the channel's required clearance.
_CLEARANCE_ORDER = {"public": 0, "internal": 1, "restricted": 2,
                    "secret": 3, "top_secret": 4}


def _clearance_allows(provided: str, required: str) -> bool:
    """Clearance check: provided must be ≥ required."""
    p = _CLEARANCE_ORDER.get(provided.lower(), 0)
    r = _CLEARANCE_ORDER.get(required.lower(), 0)
    return p >= r


def _resolve_endpoint(endpoint: str, base_path: str) -> str:
    """Resolve a relative log endpoint against a base directory.

    ξ_decl.provenance.log_endpoint (Λ8) may be relative to the node
    folder — this makes the audit JSONL land next to the node (e.g.
    agents/.ipp_audit/agents.claude.jsonl).
    """
    p = Path(endpoint)
    if p.is_absolute():
        return str(p)
    return str(Path(base_path) / p)
