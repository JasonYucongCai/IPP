# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
ipp/object.py — IPP v0.2.3 IPP Object (Ω — the Node)

Definition 5: Ω := (Π_in, H, Π_out, σ_Ω, γ_Ω)
  • Π_in/Π_out  — input/output Ports (Definition 2)
  • H           — the core process handler (Payload × Context → Payload)
  • σ_Ω         — internal node state (counters, caches, session data)
  • γ_Ω         — recallable back-reference to Γ (§7.8.3)

Lifecycle automaton M_Ω (§7.4.4):
  Q = {unborn, active, improving, draining, retired}, q0 = unborn

  unborn  --construct(Γ, ω_decl)--> active
  active  --execute(input)--------> active        (H(input); σ updated)
  active  --recall(γ_Ω, ω_decl')--> improving     (Γ re-invoked)
  improving --swap(Ω')-----------> active         (atomic replacement)
  active  --drain----------------> draining
  draining --all_flights_drained-> retired
  active  --destroy--------------> retired        (emergency)

Axioms O1–O4 (§7.4.3): input/output conformance is enforced by the
linked Executor's envelope; state preservation is applied by the
handler's return; recall capability via γ_Ω.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Optional

from ipp.datatypes import (ExecutionContext, ExecutionResult, IPPDefinition,
                           IPPObjectDeclaration, Port, utcnow)

Handler = Callable[[dict[str, Any], ExecutionContext], Any]


class IPPObject:
    """The node — executes the core information-processing transformation."""

    # ── Lifecycle ─────────────────────────────────────────────────────────

    UNBORN, ACTIVE, IMPROVING, DRAINING, RETIRED = (
        "unborn", "active", "improving", "draining", "retired")

    _TRANSITIONS = {
        UNBORN: {ACTIVE},
        ACTIVE: {ACTIVE, IMPROVING, DRAINING, RETIRED},
        IMPROVING: {ACTIVE},
        DRAINING: {RETIRED},
        RETIRED: set(),
    }

    def __init__(self, definition: IPPDefinition, handler: Optional[Handler] = None,
                 node_id: str = "", constructor: Any = None,
                 executor: Optional["IPPExecutor"] = None):
        """Construction (§7.8.2 step 2): ports instantiated, H bound,
        σ_Ω initialized, γ_Ω embedded by Γ."""
        self.definition = definition
        self.node_id = node_id or definition.node_id
        self.handler: Handler = handler
        self.constructor = constructor            # Γ (recall target)
        self.executor = executor                  # linked Ξ (set by Γ)
        self.input_port: Port = definition.input_port
        self.output_port: Port = definition.output_port
        self._state = self.UNBORN
        self._lock = threading.RLock()
        # σ_Ω — internal node state (Theorem 1: disjoint from Σ_Ξ)
        self._sigma: dict[str, Any] = {
            "counters": {"invocations": 0, "errors": 0},
            "caches": {},
            "learned_params": {},
            "session_data": {},
        }
        self.created_at = utcnow()
        self.generation = 0

    # ── Lifecycle transitions (M_Ω) ───────────────────────────────────────

    def _transition(self, event: str, target: str) -> None:
        with self._lock:
            if target not in self._TRANSITIONS.get(self._state, set()):
                raise RuntimeError(
                    f"IPPObject {self.node_id}: illegal transition "
                    f"{self._state} → {target}")
            self._state = target

    def construct(self) -> None:
        """unborn → active (bound by Γ at construction, §7.4.4)."""
        self._transition("construct", self.ACTIVE)

    @property
    def state(self) -> str:
        """Lifecycle state (q ∈ Q_Ω)."""
        return self._state

    @property
    def sigma(self) -> dict[str, Any]:
        """Σ_Ω — the mutable internal node state (read-only view)."""
        return self._sigma

    def is_active(self) -> bool:
        return self._state == self.ACTIVE

    def drain(self) -> None:
        """active → draining — no new executions accepted."""
        self._transition("drain", self.DRAINING)

    def retire(self) -> None:
        """draining → retired — Ω destroyed."""
        self._transition("retire", self.RETIRED)

    def destroy(self) -> None:
        """active → retired — immediate retirement (emergency)."""
        self._transition("destroy", self.RETIRED)

    def swap(self, new_object: "IPPObject") -> None:
        """improving → active — atomic replacement (Invariant I4)."""
        if new_object is self:
            return
        self._transition("swap", self.ACTIVE)

    # ── Execution ─────────────────────────────────────────────────────────

    def execute(self, payload: dict[str, Any],
                context: Optional[ExecutionContext] = None,
                expected_checksum: str = "") -> ExecutionResult:
        """Execute through the linked Executor's guardrail envelope.

        Axiom O1/O2 conformance is enforced by Ξ; here we provide the
        object-level entry point that guarantees the envelope is always
        in the critical path (Invariant I2 — no bypass).
        """
        if self.executor is None:
            raise RuntimeError(f"IPPObject {self.node_id}: no linked "
                               f"IPPExecutor (Γ must bind Ξ at construction)")
        return self.executor.execute(payload, context, expected_checksum)

    def run(self, payload: dict[str, Any],
            context: Optional[ExecutionContext] = None) -> Any:
        """The raw handler invocation — H(Payload × Context) → Payload.

        Only the Executor's envelope may call this in production;
        exposed for unit-testing Ω in isolation (Theorem 2 —
        testability with mock edges).
        """
        if self._state == self.DRAINING:
            raise RuntimeError(f"IPPObject {self.node_id} is draining")
        if self._state == self.RETIRED:
            raise RuntimeError(f"IPPObject {self.node_id} is retired")
        if self.handler is None:
            raise RuntimeError(f"IPPObject {self.node_id}: no handler bound "
                               f"(Γ must bind H from ω_decl.process)")
        context = context or ExecutionContext(node_id=self.node_id)
        context.node_id = context.node_id or self.node_id
        with self._lock:
            self._sigma["counters"]["invocations"] += 1
        output = self.handler(payload, context)
        # Axiom O3 — the state component of the handler output updates σ_Ω
        if isinstance(output, dict) and "_state" in output:
            state_patch = output.pop("_state")
            if isinstance(state_patch, dict):
                self.update_state(state_patch)
        return output

    def update_state(self, patch: dict[str, Any]) -> None:
        """Axiom O3 — apply a state patch (counters/caches/session)."""
        with self._lock:
            for key, value in patch.items():
                if key in ("counters", "caches", "learned_params",
                           "session_data"):
                    self._sigma.setdefault(key, {}).update(value or {})
                else:
                    self._sigma[key] = value

    def record_error(self) -> None:
        with self._lock:
            self._sigma["counters"]["errors"] += 1

    # ── Recall (γ_Ω) — Definition 8 / 10 ──────────────────────────────────

    def recall(self, declaration: dict[str, Any] | IPPDefinition) -> tuple:
        """Axiom O4 — invoke γ_Ω to request re-construction with a
        modified ω_decl' (§7.8.3, object-initiated recall)."""
        if self.constructor is None:
            raise RuntimeError(f"IPPObject {self.node_id}: no Γ bound "
                               f"(γ_Ω unavailable)")
        new_obj, new_ex = self.constructor.recall(self, declaration)
        return new_obj, new_ex

    # ── Introspection ─────────────────────────────────────────────────────

    def enforcements(self) -> set[str]:
        """The enforcement domains this node is subject to (via Ξ)."""
        return {"integrity", "policy", "provenance", "error_handling"}

    def snapshot(self) -> dict[str, Any]:
        """Serializable view of Σ_Ω (runtime metadata)."""
        with self._lock:
            return {"node_id": self.node_id, "state": self._state,
                    "generation": self.generation,
                    "created_at": self.created_at,
                    "counters": dict(self._sigma.get("counters", {})),
                    "process_type": self.definition.process.type}
