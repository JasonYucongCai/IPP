# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
ipp/object.py — IPP v0.2.8 IPP Object (Ω_k — the Node's channel process)

═══════════════════════════════════════════════════════════════════════════
 HOW THIS IS IPP — the Object's place in the protocol
═══════════════════════════════════════════════════════════════════════════

 The IPP architecture (IPP_v0.2.8_Specification.md §1) is a pipeline:

     F (Json File, declarative)  ×  𝒢 (graph context, deployment)
                     │
                     ▼
        Γ (IPPConstructor — this package's constructor.py)
                     │  7-step protocol (§8.2): Steps 1–2 build every Ω_k,
                     │  Steps 3–4 configure every Ξ_k, Step 5 resolves the
                     │  external topology τ*_k, Step 6 wires the internal
                     │  edges E_int, Step 7 returns — then Γ goes dormant.
                     ▼
        ({ (Ω_1,Ξ_1), ..., (Ω_n,Ξ_n) }, E_int)   ← |I| = 2n+1 runtime peers

 THIS FILE IS THE OBJECT SIDE of that pipeline. For each channel k of a
 node there is exactly one Ω_k — the *computation* of the node. Its twin
 Ξ_k (ipp/executor.py) is the *enforcement* of the node.

 Definition 5: Ω_k := (Π_in, H, Π_out, σ_Ω, γ_Ω)
   • Π_in/Π_out — input/output Ports (Definition 2) — the structural
                  contract at the information boundary
   • H          — the core process handler (Payload × Context → Payload)
   • σ_Ω        — internal node state (counters, caches, session data)
   • γ_Ω        — recallable back-reference to Γ (§7.8.3)

 THE TEN-LAYER TAXONOMY — which layers belong to Ω (Theorem 3, §7.2):

   Λ_Ω = { Λ1, Λ2, Λ3, Λ4, Λ6 }   ← carried by the Port (Definition 2)
   Λ_Ξ = { Λ5, Λ7, Λ8, Λ9, Λ10 }  ← carried by the Executor (executor.py)

     Λ1 Payload              → Port.core_flow.payload            (§7.1)
     Λ2 Metadata             → Port.core_flow.metadata
     Λ3 Control/Status       → Port.core_flow.control_status
        (incl. source: "external"|"internal", source_channel_id)
     Λ4 Routing/Addressing   → Port.accommodation.routing_addressing
     Λ6 Schema/Template      → Port.template.schema
     ─────────────────────────────────────────────────────────────
     Λ5 Integrity/Verification  → Ξ.integrity        (executor.py)
     Λ7 Policies/QoS            → Ξ.policy
     Λ8 Provenance/Audit        → Ξ.provenance
     Λ9 Error/Fallback          → Ξ.error_handling
     Λ10 Edge/Topology          → Ξ.edge_capabilities +
                                  F.internal_topology.edges

 Every payload that flows through Ω_k crosses BOTH factor sets: Ω owns
 the data plane (Λ1–Λ4, Λ6); Ξ wraps it in the guardrail envelope
 (Λ5, Λ7–Λ10) — see the envelope diagram in ipp/executor.py.

 THE OBJECT'S AXIOMS (spec §4.2):
   O1 Input Conformance     — enforced by the linked Ξ (ι_pre, Λ5)
   O2 Output Conformance    — enforced by the linked Ξ (ι_post, Λ5)
   O3 State Preservation    — σ_Ω updates via the handler's "_state" patch
   O4 Recall Capability     — γ_Ω → Γ re-construction (recall())
   O5 Cross-Channel State Isolation — σ_Ω,i ∩ σ_Ω,j = ∅ (Theorem 1b, I12)

 CODE MAP (read this file top to bottom):
   IPPObject class ............ the Ω_k runtime peer
     _TRANSITIONS ............. the lifecycle automaton M_Ω (§4.3)
     __init__ ................. Γ construction Step 2: ports ← F.channels[k]
     construct/drain/... ...... M_Ω transitions
     execute() ................ the I2 "no bypass" entry point → Ξ envelope
     run() .................... the raw handler invocation H(payload, ctx)
     update_state() ........... Axiom O3 state patches
     recall() ................. Axiom O4 / Definition 15 — γ_Ω ↝ Γ
     enforcements()/snapshot()  introspection (Λ8-friendly metadata)
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Optional

from ipp.datatypes import (ExecutionContext, ExecutionResult, IPPDefinition,
                           IPPObjectDeclaration, Port, utcnow)

Handler = Callable[[dict[str, Any], ExecutionContext], Any]


class IPPObject:
    """Ω_k — the node's channel computation peer.

    The Object is deliberately DUMB about the protocol: it does not
    check checksums (Λ5), enforce policy (Λ7), audit (Λ8), handle
    errors (Λ9), or route (Λ10) — that is the linked Executor's job.
    It only:
      1. exposes its Ports (Λ1–Λ4, Λ6 — Definition 2),
      2. runs the handler H (the node's core transformation),
      3. keeps its own state σ_Ω (Axiom O3/O5),
      4. recalls Γ when it wants to improve itself (Axiom O4).

    The Object is unaware of whether its inputs arrive from external
    edges or internal edges — that distinction lives in the Context
    (Λ3: source_kind) and the Executor's routing (Theorem 1d: internal
    edges carry payload copies, never state).
    """

    # ── Lifecycle (M_Ω — the Object's finite state machine, §4.3) ────────
    # Each channel object runs its OWN independent automaton; Ω_1 may be
    # "active" while Ω_2 is "draining" (Theorem 1b, I12 — no shared
    # lifecycle).
    #
    #   unborn  --construct(Γ, ω_decl)--> active
    #   active  --execute(input)--------> active        (H(input); σ updated)
    #   active  --recall(γ_Ω, ω_decl')--> improving     (Γ re-invoked)
    #   improving --swap(Ω')-----------> active         (atomic replacement)
    #   active  --drain----------------> draining       (no new executions)
    #   draining --all_flights_drained-> retired        (destroyed)
    #   active  --destroy--------------> retired        (emergency)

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
                 executor: Optional["IPPExecutor"] = None,
                 channel_id: str = "default"):
        """Construction (§8.2 step 2): ports instantiated, H bound,
        σ_Ω initialized, γ_Ω embedded by Γ.

        This is Γ's Step 2 of the 7-step construction protocol — called
        by IPPConstructor.construct_all() once per channel k:
          • ports ← F.channels[k].ipp_object.input/output  (Λ1–Λ4, Λ6)
          • handler ← bound by the folder module (Γ ∈ A_λ) or the agent
            (Γ ∈ A_LLM, Theorem 4)
          • σ_Ω ← the empty initial state
          • γ_Ω ← constructor (this peer can recall Γ at any time)
        """
        self.definition = definition
        self.node_id = node_id or definition.node_id
        self.channel_id = channel_id or "default"
        self.handler: Handler = handler
        self.constructor = constructor            # Γ (recall target — γ_Ω)
        self.executor = executor                  # linked Ξ (set by Γ)
        chan = definition.channel(self.channel_id)
        self.input_port: Port = chan.ipp_object.input
        self.output_port: Port = chan.ipp_object.output
        self._state = self.UNBORN
        self._lock = threading.RLock()
        # σ_Ω — internal node state (Theorem 1: disjoint from Σ_Ξ).
        # Axiom O5: NO channel object may read/write another channel's
        # state; internal edges carry payloads, never state.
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
        """One legal automaton step. Illegal transitions raise (the FSM
        is the single source of truth for Ω's lifecycle — §4.3)."""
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

        THIS IS THE I2 "NO BYPASS" ENTRY POINT: Ω can never be invoked
        without passing through Ξ's envelope (ι_pre → π → Ω → ι_post →
        ρ → τ*). The Object-side execute() is a thin forwarder — all
        enforcement (Axioms O1/O2 conformance) happens in the envelope.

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

        THIS IS THE Ω_STEP OF THE ENVELOPE: the actual computation.
        It is the ONLY place in the whole platform where the node's
        core transformation executes. Everything before this line is
        Λ5/Λ7 enforcement (in Ξ); everything after is Λ5/Λ8/Λ10 (in Ξ).

        Only the Executor's envelope may call this in production;
        exposed for unit-testing Ω in isolation (Theorem 2 —
        testability with mock edges). Axiom O1 (input conformance) and
        O2 (output conformance) are enforced by the CALLER (Ξ's ι_pre /
        ι_post) — never here.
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
        # Axiom O3 — the state component of the handler output updates σ_Ω.
        # A handler may return {"_state": {...}} alongside its payload;
        # Ω extracts the patch and applies it to σ_Ω (counters, caches,
        # learned_params, session_data). This is how a channel learns
        # between turns WITHOUT touching any other channel's state (O5).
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
        """Count a handler failure into σ_Ω (fed by Ξ's ε domain)."""
        with self._lock:
            self._sigma["counters"]["errors"] += 1

    # ── Recall (γ_Ω) — Definition 15/16, Axiom O4 ─────────────────────────
    # The Object can request its OWN improvement at any time: it calls
    # γ_Ω (the embedded reference to Γ) with a modified ω_decl' and Γ
    # re-constructs ONLY this channel (hot-swap, atomic, I4/I5). The
    # Json File is never edited by this operation (I11).

    def recall(self, declaration: dict[str, Any] | IPPDefinition,
               channels: Optional[dict[str, tuple]] = None) -> tuple:
        """Axiom O4 — invoke γ_Ω to request re-construction with a
        modified ω_decl' (§7.8.3, object-initiated recall).

        ``channels`` optionally passes the live sibling map so Γ can
        re-wire internal edges across the whole node (coordinated
        recall, §6.3). Returns the NEW (Ω_k', Ξ_k') pair.
        """
        if self.constructor is None:
            raise RuntimeError(f"IPPObject {self.node_id}: no Γ bound "
                               f"(γ_Ω unavailable)")
        new_obj, new_ex = self.constructor.recall(self, declaration,
                                                  channels=channels)
        return new_obj, new_ex

    # ── Introspection ─────────────────────────────────────────────────────

    def enforcements(self) -> set[str]:
        """The enforcement domains this node is subject to (via Ξ).

        Maps to the Λ_Ξ factor set: integrity (Λ5), policy (Λ7),
        provenance (Λ8), error_handling (Λ9). Edge/topology (Λ10) is
        enforced at dispatch time.
        """
        return {"integrity", "policy", "provenance", "error_handling"}

    def snapshot(self) -> dict[str, Any]:
        """Serializable view of Σ_Ω (runtime metadata — Λ8 friendly).

        Used by the registry's get_node_info() and the web API; shows
        the Object's lifecycle state, generation (I5), and counters.
        """
        with self._lock:
            return {"node_id": self.node_id, "state": self._state,
                    "channel_id": self.channel_id,
                    "generation": self.generation,
                    "created_at": self.created_at,
                    "counters": dict(self._sigma.get("counters", {})),
                    "process_type": self.definition.channel(
                        self.channel_id).ipp_object.process.type}
