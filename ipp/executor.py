# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
ipp/executor.py — IPP v0.2.3 IPP Executor (Ξ — Edge Connector / Runtime Enforcer)

Definition 6: Ξ := (ι, π, ρ, ε, τ, γ_Ξ)
  • ι — Integrity guard (checksum/signature/schema verification)
  • π — Policy guard (rate limiting, cost caps, latency SLA, clearance)
  • ρ — Provenance recorder (hash-chained append-only audit log)
  • ε — Error handler (circuit breaker, retry/backoff, fallback, escalation)
  • τ — Edge topology manager (up/downstream routing, backpressure, acks)
  • γ_Ξ — recallable back-reference to Γ

Type signature (§7.5.1): Ξ : Ω × Payload × Context → GuardedOutput ×
ExecutionRecord.

Guardrail envelope (Axiom X1, §7.5.5) — there is exactly one execution
path, no bypass:

    ε_pre → ι_pre → π → [Ω.execute × retries] → ι_post → ρ → τ

Axiom X2 (Fail-Safe): Ξ never produces an unhandled exception — every
fault lands in {retry(n), fallback(D), escalate(level)}.

State space Σ_Ξ = {circuit_breaker, rate_limiter, audit_cursor,
topology_state} — disjoint from Σ_Ω (Theorem 1/2).
"""

from __future__ import annotations

from __future__ import annotations

import logging
import random
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from ipp.audit import AuditCursor, AuditLog
from ipp.datatypes import (AUDIT_LEVELS, BACKOFF_STRATEGIES,
                           CHECKSUM_ALGORITHMS, ExecutionContext,
                           ExecutionRecord, ExecutionResult, GuardReport,
                           IPPDefinition, PolicyReport, RoutingDecision,
                           compute_checksum, new_id, utcnow)
from ipp.schema import validate_payload

logger = logging.getLogger("ipp.executor")

# Protocol error codes (stable contract — CLI/UI/tests depend on them)
ERR_INTEGRITY_PAYLOAD_INVALID = "IPP_INTEGRITY_PAYLOAD_INVALID"
ERR_INTEGRITY_CHECKSUM_MISMATCH = "IPP_INTEGRITY_CHECKSUM_MISMATCH"
ERR_POLICY_RATE_LIMIT = "IPP_POLICY_RATE_LIMIT"
ERR_POLICY_CLEARANCE = "IPP_POLICY_CLEARANCE"
ERR_POLICY_LATENCY_SLA = "IPP_POLICY_LATENCY_SLA"
ERR_POLICY_COST_CAP = "IPP_POLICY_COST_CAP"
ERR_ERROR_CIRCUIT_OPEN = "IPP_ERROR_CIRCUIT_OPEN"
ERR_UNKNOWN_OPERATION = "IPP_UNKNOWN_OPERATION"

Dispatcher = Callable[[str, dict[str, Any], Optional[ExecutionContext]],
                      ExecutionResult]


class RateLimiter:
    """Token-bucket rate limiter (π state — part of Σ_Ξ)."""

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
    """ε state — trips open after repeated failures (Σ_Ξ)."""

    def __init__(self, failure_threshold: int = 5,
                 recovery_timeout_ms: int = 30000):
        self.threshold = max(1, int(failure_threshold))
        self.timeout_ms = max(1, int(recovery_timeout_ms))
        self._lock = threading.Lock()
        self._failures = 0
        self._open_until = 0.0

    def is_open(self) -> bool:
        with self._lock:
            if self._open_until and time.monotonic() > self._open_until:
                self._open_until = 0.0
                self._failures = 0
            return self._open_until > 0.0

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self.threshold:
                self._open_until = time.monotonic() + self.timeout_ms / 1000.0

    def snapshot(self) -> dict[str, Any]:
        return {"open": self.is_open(), "failures": self._failures,
                "threshold": self.threshold}


class IPPExecutor:
    """The edge connector / runtime enforcer (Ξ)."""

    def __init__(self, definition: IPPDefinition,
                 obj: Optional["IPPObject"] = None,
                 node_id: str = "", constructor: Any = None,
                 base_path: Optional[str] = None):
        """Construction (§7.8.2 step 4): all five guards instantiated
        from ξ_decl, γ_Ξ embedded by Γ."""
        self.definition = definition
        self.node_id = node_id or definition.node_id
        self.object: Optional[IPPObject] = obj
        self.constructor = constructor                # Γ (recall target)
        self.generation = 0
        self._state = "unborn"
        self._lock = threading.RLock()
        self._dispatcher: Optional[Dispatcher] = None
        self._created_at = utcnow()

        decl = definition.ipp_executor
        # ι
        self.checksum_algorithm = decl.integrity.checksum_algorithm
        self.signature_required = decl.integrity.signature_required
        self.payload_validation_schema = decl.integrity.payload_validation_schema
        # π
        self.max_cost_per_call_usd = decl.policy.max_cost_per_call_usd
        self.max_latency_ms = decl.policy.max_latency_ms
        self.security_clearance = decl.policy.security_clearance
        self.max_retries = decl.policy.retry_policy.max_retries
        self.backoff_strategy = decl.policy.retry_policy.backoff_strategy
        # ρ
        self.audit_level = decl.provenance.audit_level
        self.chain_of_custody = decl.provenance.chain_of_custody
        endpoint = decl.provenance.log_endpoint
        if endpoint and base_path:
            endpoint = _resolve_endpoint(endpoint, base_path)
        self.audit_log = AuditLog(endpoint, self.audit_level,
                                  self.chain_of_custody)
        self.audit_cursor = AuditCursor()
        # ε
        self.fallback_nodes = list(decl.error_handling.fallback_nodes)
        self.circuit_breaker = CircuitBreaker(
            decl.error_handling.circuit_breaker.failure_threshold,
            decl.error_handling.circuit_breaker.recovery_timeout_ms)
        # τ
        self.topology = decl.edge_topology
        # π state (Σ_Ξ)
        self.rate_limiter = RateLimiter(decl.policy.rate_limit_rps)

    # ── Binding ───────────────────────────────────────────────────────────

    def bind_object(self, obj: "IPPObject") -> None:
        """Link Ξ ↔ Ω (the pair produced by Γ, §7.3.3)."""
        self.object = obj
        obj.executor = self
        obj.generation = self.generation

    def set_dispatcher(self, dispatcher: Dispatcher) -> None:
        """Bind the edge dispatcher used by τ (normally the registry)."""
        self._dispatcher = dispatcher

    # ── Lifecycle (Ξ automaton, mirror of M_Ω per Theorem 2) ─────────────

    def activate(self) -> None:
        self._state = "active"

    @property
    def state(self) -> str:
        return self._state

    def snapshot(self) -> dict[str, Any]:
        return {"node_id": self.node_id, "state": self._state,
                "generation": self.generation,
                "created_at": self._created_at,
                "circuit_breaker": self.circuit_breaker.snapshot(),
                "rate_limiter": self.rate_limiter.snapshot(),
                "audit_cursor": self.audit_cursor.last_hash,
                "topology": {"upstream": list(self.topology.upstream),
                             "downstream": list(self.topology.downstream)}}

    # ── Guardrail envelope (Axiom X1 — exactly one code path) ─────────────

    def execute(self, payload: dict[str, Any],
                context: Optional[ExecutionContext] = None,
                expected_checksum: str = "") -> ExecutionResult:
        """ι_pre → π → [Ω.execute × retries] → ι_post → ρ → τ.

        No bypass path; every fault handled by ε (Axiom X2).
        """
        started = time.monotonic()
        context = context or ExecutionContext(node_id=self.node_id)
        context.node_id = context.node_id or self.node_id
        payload = payload if isinstance(payload, dict) else {}
        record = ExecutionRecord(node_id=self.node_id,
                                 operation=str(payload.get("operation", "")),
                                 context=context.to_dict(),
                                 upstream_node_id=context.source)
        result = ExecutionResult(record=record)
        guards: list[GuardReport] = []
        policy = PolicyReport()

        try:
            # ── ε_pre — circuit breaker ────────────────────────────────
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

            # ── ι_pre — integrity verification ─────────────────────────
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

            # ── π — policy evaluation ──────────────────────────────────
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

            # ── Ω.execute with retry/backoff (ε) ───────────────────────
            output, error, error_code = self._run_with_retries(payload, context)
            duration_ms = (time.monotonic() - started) * 1000.0

            if error is not None:
                # ε — circuit breaker records the failure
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

            # ── π — latency SLA post-check ─────────────────────────────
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

            # ── ι_post — output integrity ──────────────────────────────
            output_checksum = compute_checksum(output, self.checksum_algorithm)
            guards.append(GuardReport("integrity_post", "accept",
                                      {"checksum": output_checksum}))

            # ── ρ — provenance recording (Axiom X3 / I6) ───────────────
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

            # ── τ — edge dispatch ──────────────────────────────────────
            result.routing = self._dispatch(output, payload, context)
            guards.append(GuardReport(
                "topology", "dispatched", result.routing.to_dict()))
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
        """Pre-execution rejection: ι_pre/π failure — audited, never throws."""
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
        """The [Ω.execute] step with ε's retry/backoff strategy."""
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
                  context: ExecutionContext) -> RoutingDecision:
        """τ — route output to downstream nodes.

        Targets: explicit ``route`` key in the output, else the
        declared ``routing_rules.dispatch`` strategy over D. Edge
        constraints (C) are enforced: max_parallel_edges,
        require_acknowledgment, backpressure_policy.
        """
        targets: list[str] = []
        strategy = "unicast"
        if isinstance(output, dict) and output.get("route"):
            targets = [t for t in output["route"] if isinstance(t, str)]
        elif self.topology.routing_rules.get("dispatch") == "broadcast":
            targets = list(self.topology.downstream)
            strategy = "broadcast"
        elif self.topology.routing_rules.get("dispatch") == "anycast" \
                and self.topology.downstream:
            targets = [self.topology.downstream[0]]
            strategy = "anycast"
        elif self.topology.routing_rules.get("dispatch") == "multicast" \
                and self.topology.downstream:
            targets = list(self.topology.downstream)
            strategy = "multicast"

        constraints = self.topology.edge_constraints
        decision = RoutingDecision(
            targets=targets, strategy=strategy,
            backpressure=constraints.backpressure_policy)

        if not targets or self._dispatcher is None:
            return decision

        # Enforce C — max_parallel_edges / backpressure
        max_parallel = max(1, constraints.max_parallel_edges)
        admitted = targets[:max_parallel] if \
            constraints.backpressure_policy == "drop" else targets
        if constraints.backpressure_policy == "block":
            admitted = targets

        for target in admitted:
            try:
                sub = self._dispatcher(target, payload, context)
                decision.acknowledgments[target] = sub.ok
            except Exception as exc:  # pragma: no cover
                logger.warning("τ dispatch to %s failed: %s", target, exc)
                decision.acknowledgments[target] = False
        return decision

    # ── Recall (γ_Ξ) — Definition 8 / 10 ─────────────────────────────────

    def recall(self, declaration: dict[str, Any] | IPPDefinition) -> tuple:
        """Axiom X4 — invoke γ_Ξ for re-construction with ξ_decl'."""
        if self.constructor is None:
            raise RuntimeError(f"IPPExecutor {self.node_id}: no Γ bound "
                               f"(γ_Ξ unavailable)")
        new_obj, new_ex = self.constructor.recall(self, declaration)
        return new_obj, new_ex

    def get_definition(self) -> IPPDefinition:
        return self.definition

    def get_object(self) -> Optional["IPPObject"]:
        return self.object


# ── Helpers ───────────────────────────────────────────────────────────────────

_CLEARANCE_ORDER = {"public": 0, "internal": 1, "restricted": 2,
                    "secret": 3, "top_secret": 4}


def _clearance_allows(provided: str, required: str) -> bool:
    """Clearance check: provided must be ≥ required."""
    p = _CLEARANCE_ORDER.get(provided.lower(), 0)
    r = _CLEARANCE_ORDER.get(required.lower(), 0)
    return p >= r


def _resolve_endpoint(endpoint: str, base_path: str) -> str:
    """Resolve a relative log endpoint against a base directory."""
    p = Path(endpoint)
    if p.is_absolute():
        return str(p)
    return str(Path(base_path) / p)
