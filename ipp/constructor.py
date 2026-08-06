# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
ipp/constructor.py — IPP v0.2.8 IPP Constructor (Γ — Independent Agent)

Definition 4: Γ ∈ A s.t. Γ ⊩ F × 𝒢 ↝ ({ (Ω_k, Ξ_k[τ*_k]) | k = 1..n },
                                        E_int)

Γ is the independent agent responsible for the initial construction and
subsequent re-construction of every channel's (Ω_k, Ξ_k) pair, AND for
the specification of the realized topologies τ*_k. It reads F together
with the graph context 𝒢 (§3.2) and produces the n channel pairs with
τ* built into each Ξ_k and internal edges wired (Step 6). Γ is not a
pure function — its handler binding may incorporate reasoning, code
generation, or human judgment (§8.4, Theorem 4). After construction Γ
is dormant (Lemma 1) but recallable by any peer.

Construction protocol P_construct (§8.2) — the seven steps:
  1–2. For each channel k: parse ω_decl_k; construct Ω_k — ports, H
       bound, σ_Ω,k, γ_Ω,k embedded
  3–4. For each channel k: parse ξ_decl_k; configure guards — ι_k, π_k,
       ρ_k, ε_k (each Ξ_k gets its own independent guardrails, audit
       log, and topology — I13)
  5.    For each channel k: RESOLVE external topology (§3.3) — τ*_k
       (external) = resolve(K_τ,k, 𝒢):
       a. read K_τ,k = ξ_decl_k.edge_capabilities
       b. query 𝒢 (registry 𝒩, candidates ℰ_cand, intent 𝒫_sup)
       c. enumerate admissible wiring set 𝒲 ⊆ 𝒯(K_τ,k)
       d. select τ* ∈ 𝒲 — open-port topology if 𝒲 = ∅
       e. embed external τ* into Ξ_k (built-in); embed γ_Ξ,k
  6.    WIRE INTERNAL TOPOLOGY (§8.2 Step 6):
       a. read E_int from F.internal_topology (empty if absent)
       b. validate G_int is a port-level DAG (Invariant I15) — reject
          cyclic files (Theorem 9)
       c. for each internal edge e = ((c_s,output),(c_t,input),μ,θ):
          - add e to I^out_{c_s} (outgoing edges of the source executor)
          - add e to I^in_{c_t} (incoming edges of the target executor)
          - blocking edges: wire the completion-signal path from Ξ_{c_t}
            back to Ξ_{c_s} (the node-channel routing table)
       d. embed I^out_k / I^in_k into each Ξ_k's τ*_k (Definition 14)
  7.    Return ({ (Ω_k, Ξ_k[τ*_k]) }, E_int); Γ becomes dormant (Lemma 1)

Recall semantics (§8.3, Definition 16) — seven modes:
  Object-initiated:      Ω_k ──γ_Ω──► Γ(F[channels[k] ← channel'_k]) ──► Ω_k'
  Executor-initiated:    Ξ_k ──γ_Ξ──► Γ(F[channels[k] ← channel'_k]) ──► Ξ_k'
  Topology re-resolution: Ξ_k ──γ_Ξ──► Γ(K_τ,k × 𝒢') ──► τ*_k' ──► Ξ_k'
                         (the Json File is never edited — I11)
  Internal re-spec:      Γ(F[internal_topology ← E_int']) ──► all Ξ_k
                         re-wired atomically (recall_internal)
  Channel addition:      Γ(F with new channel) ──► (Ω_{n+1}, Ξ_{n+1})
  Channel removal:       drain + destroy channel k; remove incident
                         internal edges
  Coordinated:           (Ω_k, Ξ_k) ∀k ──► Γ(F') ──► all pairs

Invariant I8: Γ ⊄ F — Γ reads F as input but is structurally external.
"""

from __future__ import annotations

import copy
import logging
from pathlib import Path
from typing import Any, Callable, Optional, Type

from ipp.datatypes import (EdgeCapabilitySpace, IPPDefinition,
                           InternalTopology, RealizedTopology, utcnow)
from ipp.executor import IPPExecutor
from ipp.object import IPPObject
from ipp.schema import load_definition_file, validate_internal_topology

logger = logging.getLogger("ipp.constructor")

AgentLike = Callable[[str], Optional[Callable]]   # Γ ∈ A — reasoning agent
HandlerLike = Callable[[dict, Any], Any]

# Keys used in the graph context 𝒢 (Definition 12):
#   "registry"   — 𝒩: node_id → {capabilities, state}
#   "candidates" — ℰ_cand: list of compatible (source, target) pairs
#   "intent"     — 𝒫_sup: supervisor wiring preferences


class IPPConstructor:
    """Γ — constructs the runtime peer set ({Ω_k, Ξ_k}, E_int) from F × 𝒢."""

    # A — the agent class membership is open: LLM / code-gen / human / λ.
    # ``agent`` may be any callable that turns a process.description into
    # a concrete handler (the λ case is the default: caller-provided).

    def __init__(self, agent: Optional[AgentLike] = None):
        self.agent = agent
        self._construct_count = 0
        self._recall_count = 0
        self._resolution_count = 0
        self._wired_internal = InternalTopology()   # last wired E_int

    # ── The construction relation ⊩ ───────────────────────────────────────

    def construct_all(self, definition: IPPDefinition,
                      handler: Optional[HandlerLike] = None,
                      object_cls: Type[IPPObject] = IPPObject,
                      executor_cls: Type[IPPExecutor] = IPPExecutor,
                      base_path: Optional[str] = None,
                      dispatcher: Optional[Callable] = None,
                      graph_context: Optional[dict[str, Any]] = None,
                      realized_topology: Optional[RealizedTopology] = None,
                      realized_channel_id: str = "default",
                      resolution_policy: str = "constructor_resolved",
                      audit_resolution: bool = True,
                      handlers: Optional[dict[str, HandlerLike]] = None,
                      object_classes: Optional[dict[str, Type[IPPObject]]] = None,
                      executor_classes: Optional[dict[str, Type[IPPExecutor]]] = None
                      ) -> tuple[dict[str, tuple[IPPObject, IPPExecutor]],
                                 InternalTopology]:
        """P_construct — F × 𝒢 ↝ ({ (Ω_k, Ξ_k[τ*_k]) }, E_int).

        All seven steps: per-channel object/guard construction, per-
        channel external topology resolution, internal edge wiring, and
        activation. Returns a dict ``{channel_id: (Ω_k, Ξ_k)}`` plus the
        wired internal topology E_int.

        The handler binding per channel resolves in order:
          1. ``handlers[channel_id]`` (per-channel map),
          2. the single ``handler`` argument (Γ ∈ A_λ — applies to all
             channels; the v0.2.2 case),
          3. the bound agent (Γ ∈ A_LLM / A_code-gen — reasoning over
             ω_decl.process.description, Theorem 4),
          4. deferred — Ω runs with no handler until the folder binds it.
        """
        channels = definition.channels
        if not channels:
            raise ValueError(f"{definition.node_id}: F declares zero "
                             f"channels (n ≥ 1 required, §2.1)")
        peers: dict[str, tuple[IPPObject, IPPExecutor]] = {}

        # ── Steps 1–2 — construct all objects; Steps 3–4 — configure
        #    all guards (per channel: Ω_k, Ξ_k) ─────────────────────────
        for channel_decl in channels:
            cid = channel_decl.channel_id
            o_cls = (object_classes or {}).get(cid, object_cls)
            e_cls = (executor_classes or {}).get(cid, executor_cls)
            h = (handlers or {}).get(cid, handler)
            obj = o_cls(definition, handler=h, constructor=self,
                        channel_id=cid)
            obj.generation = self._construct_count
            ex = e_cls(definition, obj=obj, constructor=self,
                       base_path=base_path, channel_id=cid)
            ex.generation = self._construct_count
            ex.bind_object(obj)
            if dispatcher is not None:
                ex.set_dispatcher(dispatcher)
            peers[cid] = (obj, ex)

        # ── Step 5 — RESOLVE external topology τ*_k per channel ────────
        for cid, (_, ex) in peers.items():
            k_tau = definition.channel(cid).ipp_executor.edge_capabilities
            if realized_topology is not None and \
                    cid == (realized_channel_id or "default"):
                tau = realized_topology
                self._conformance_check(k_tau, tau, definition.node_id)
            else:
                tau = self.resolve(k_tau, graph_context or {},
                                   definition.node_id,
                                   resolution_policy, channel_id=cid)
            ex.install_topology(tau)
            self._resolution_count += 1
            if audit_resolution:
                ex.audit_resolution(tau)

        # ── Step 6 — WIRE INTERNAL TOPOLOGY (§8.2 Step 6) ──────────────
        internal = self._wire_internal(definition, peers)
        self._wired_internal = internal

        # ── Step 7 — activate all; Γ becomes dormant (Lemma 1) ─────────
        for obj, ex in peers.values():
            obj.construct()
            ex.activate()
        self._construct_count += 1
        return peers, internal

    def _wire_internal(self, definition: IPPDefinition,
                       peers: dict[str, tuple[IPPObject, IPPExecutor]]
                       ) -> InternalTopology:
        """Step 6 — validate E_int (DAG) and wire internal edges into
        each executor's routing table (I^out / I^in, Definition 14).

        Always resets I^out / I^in for every channel — the empty
        topology is a valid re-wiring (remove_channel, recall_internal
        with zero edges, I15).
        """
        internal = definition.internal_topology
        # b. DAG validation — Invariant I15 / Theorem 9: reject ANY
        #    internal-topology violation (R1–R4: direction, distinct
        #    channels, valid references, port-level DAG). This is the
        #    Constructor's independent enforcement at build time — the
        #    schema already checked the file at load, but Γ re-checks
        #    every in-memory definition (recall_internal, add_channel,
        #    coordinated hot-swap).
        violations = validate_internal_topology(definition.to_dict())
        if violations:
            raise ValueError(
                f"{definition.node_id}: internal topology rejected — "
                f"{violations[0]}")

        node_channels = {cid: ex for cid, (_, ex) in peers.items()}
        for ex in node_channels.values():
            ex.set_node_channels(node_channels)

        outgoing: dict[str, list[dict[str, Any]]] = {}
        incoming: dict[str, list[dict[str, Any]]] = {}
        for edge in internal.edges:
            src, dst = edge.from_channel_id, edge.to_channel_id
            outgoing.setdefault(src, []).append(edge.to_dict())
            incoming.setdefault(dst, []).append(edge.to_dict())

        for cid, (_, ex) in peers.items():
            tau = ex.realized_topology
            if tau is None:
                tau = RealizedTopology()
                ex.install_topology(tau)
            tau.internal_out = outgoing.get(cid, [])
            tau.internal_in = incoming.get(cid, [])
        return internal

    def construct(self, definition: IPPDefinition,
                  handler: Optional[HandlerLike] = None,
                  object_cls: Type[IPPObject] = IPPObject,
                  executor_cls: Type[IPPExecutor] = IPPExecutor,
                  base_path: Optional[str] = None,
                  dispatcher: Optional[Callable] = None,
                  graph_context: Optional[dict[str, Any]] = None,
                  realized_topology: Optional[RealizedTopology] = None,
                  resolution_policy: str = "constructor_resolved",
                  audit_resolution: bool = True,
                  handlers: Optional[dict[str, HandlerLike]] = None,
                  object_classes: Optional[dict[str, Type[IPPObject]]] = None,
                  executor_classes: Optional[dict[str, Type[IPPExecutor]]] = None
                  ) -> tuple:
        """P_construct — F × 𝒢 ↝ ((Ω_1, Ξ_1), ...). Returns the FIRST
        channel's (Ω, Ξ) pair — the single-channel deployment case
        (channel_id "default") — for backward compatibility with folder
        modules. Use ``construct_all`` for the full peer set."""
        peers, _ = self.construct_all(
            definition, handler=handler, object_cls=object_cls,
            executor_cls=executor_cls, base_path=base_path,
            dispatcher=dispatcher, graph_context=graph_context,
            realized_topology=realized_topology,
            resolution_policy=resolution_policy,
            audit_resolution=audit_resolution,
            handlers=handlers, object_classes=object_classes,
            executor_classes=executor_classes)
        first = peers[definition.channels[0].channel_id]
        return first[0], first[1]

    def construct_from_dict(self, definition: dict[str, Any],
                            handler: Optional[HandlerLike] = None,
                            object_cls: Type[IPPObject] = IPPObject,
                            executor_cls: Type[IPPExecutor] = IPPExecutor,
                            base_path: Optional[str] = None,
                            dispatcher: Optional[Callable] = None,
                            graph_context: Optional[dict[str, Any]] = None,
                            realized_topology: Optional[RealizedTopology] = None
                            ) -> IPPExecutor:
        """Construct from a raw definition dict; returns Ξ (convenience)."""
        _, ex = self.construct(IPPDefinition.from_dict(copy.deepcopy(definition)),
                               handler=handler, object_cls=object_cls,
                               executor_cls=executor_cls,
                               base_path=base_path, dispatcher=dispatcher,
                               graph_context=graph_context,
                               realized_topology=realized_topology)
        return ex

    def construct_from_file(self, path: Path | str,
                            handler: Optional[HandlerLike] = None,
                            object_cls: Type[IPPObject] = IPPObject,
                            executor_cls: Type[IPPExecutor] = IPPExecutor,
                            dispatcher: Optional[Callable] = None,
                            graph_context: Optional[dict[str, Any]] = None,
                            realized_topology: Optional[RealizedTopology] = None
                            ) -> IPPExecutor:
        """Construct from an IPP Json File; returns Ξ (convenience)."""
        path = Path(path)
        definition = load_definition_file(path)
        _, ex = self.construct(definition, handler=handler,
                               object_cls=object_cls,
                               executor_cls=executor_cls,
                               base_path=str(path.parent),
                               dispatcher=dispatcher,
                               graph_context=graph_context,
                               realized_topology=realized_topology)
        return ex

    # ── Step 5 — Topology Resolution (§3.3, Definition 13) ────────────────

    def resolve(self, k_tau: EdgeCapabilitySpace,
                graph_context: dict[str, Any],
                node_id: str = "",
                resolution_policy: str = "constructor_resolved",
                channel_id: str = "default") -> RealizedTopology:
        """resolve: K_τ × 𝒢 → τ* ∈ 𝒯(K_τ).

        The five-step resolution event:
          1. (K_τ already read — passed in)
          2. Query 𝒢 — candidates from ``graph_context["candidates"]``
             (or recomputed from ``graph_context["registry"]``)
          3. Enumerate the admissible wiring set 𝒲
          4. Select τ* — guided by supervisor intent 𝒫_sup; the
             open-port topology if 𝒲 = ∅ (unmatched classes remain
             unbound for later re-resolution)
          5. (embedding into Ξ is done by the caller — install_topology)

        Resolution of different channels is independent (§3.3).
        """
        g = graph_context or {}
        registry = g.get("registry") or {}
        candidates = g.get("candidates") or []
        intent = g.get("intent") or {}

        # Step 2 — query 𝒢: derive candidates if not precomputed.
        if not candidates and registry:
            candidates = self._enumerate_candidates(node_id, registry, k_tau)

        # Filter to this node's edges.
        upstream_cands = [c for c in candidates
                          if isinstance(c, tuple) and len(c) == 2
                          and c[1] == node_id]
        downstream_cands = [c for c in candidates
                            if isinstance(c, tuple) and len(c) == 2
                            and c[0] == node_id]
        if isinstance(candidates, list) and candidates and \
                isinstance(candidates[0], dict):
            upstream_cands = [c for c in candidates
                              if c.get("target") == node_id]
            downstream_cands = [c for c in candidates
                                if c.get("source") == node_id]

        # Step 3 — enumerate admissible wiring set 𝒲
        upstream_all = sorted({c[0] if isinstance(c, tuple) else c.get("source")
                               for c in upstream_cands} - {node_id})
        downstream_all = sorted({c[1] if isinstance(c, tuple) else c.get("target")
                                 for c in downstream_cands} - {node_id})

        # Step 4 — select τ*: supervisor intent (preferred peers) first,
        # then capability-space classes with open-port fallback.
        up = self._select_peers(upstream_all, intent.get("prefer_upstream"),
                                k_tau.upstream_compatible)
        down = self._select_peers(downstream_all,
                                  intent.get("prefer_downstream"),
                                  k_tau.downstream_compatible)

        envelope = k_tau.constraint_envelope
        max_parallel = max(1, envelope.max_parallel_edges)
        if len(down) > max_parallel:
            down = down[:max_parallel]

        tau = RealizedTopology(
            upstream=up, downstream=down,
            routing_rules={"dispatch": self._pick_routing_mode(
                k_tau, intent.get("preferred_routing", ""))},
            edge_constraints=envelope,
            resolution_policy=envelope.resolution_policy
            if envelope.resolution_policy != "open"
            else resolution_policy,
            graph_snapshot={"registry": sorted(registry),
                            "candidates": len(candidates),
                            "intent": copy.deepcopy(intent)},
        )
        logger.info("Γ resolved τ* for %s: U*=%s D*=%s (modes=%s)",
                    node_id or "?", up, down, tau.routing_rules)
        return tau

    def _select_peers(self, available: list[str], preferred: list,
                      classes) -> list[str]:
        """Select concrete peers: preferred (supervisor intent) first,
        then the full admissible set — bounded by the class ranges."""
        peers: list[str] = []
        pref = [p for p in (preferred or []) if p in available]
        peers.extend(p for p in pref if p not in peers)
        peers.extend(p for p in available if p not in peers)

        cap = 16
        for cls in classes:
            rng = getattr(cls, "edge_count_range", None)
            if rng is not None and rng.max:
                cap = max(cap, rng.max)
        envelope = getattr(self, "_max_parallel", None)
        if envelope:
            cap = max(cap, envelope)
        return peers[:max(cap, 1)]

    @staticmethod
    def _pick_routing_mode(k_tau: EdgeCapabilitySpace, preferred: str) -> str:
        """Choose R*'s dispatch strategy from the supported modes."""
        modes = list(k_tau.routing_modes) or ["unicast"]
        if preferred in modes:
            return preferred
        for fallback in ("unicast", "multicast", "broadcast", "anycast"):
            if fallback in modes:
                return fallback
        return "unicast"

    def _enumerate_candidates(self, node_id: str, registry: dict,
                              k_tau: EdgeCapabilitySpace) -> list[tuple]:
        """ℰ_cand — candidate edge pairs compatible with K_τ (§3.2)."""
        candidates: list[tuple] = []
        up_classes = {c.node_class for c in k_tau.upstream_compatible}
        down_classes = {c.node_class for c in k_tau.downstream_compatible}
        for other_id in registry:
            if other_id == node_id:
                continue
            other = registry[other_id] or {}
            other_class = other.get("node_class", "any")
            if "any" in up_classes or other_class in up_classes:
                candidates.append((other_id, node_id))
            if "any" in down_classes or other_class in down_classes:
                candidates.append((node_id, other_id))
        return candidates

    @staticmethod
    def _conformance_check(k_tau: EdgeCapabilitySpace, tau: RealizedTopology,
                           node_id: str) -> None:
        """Theorem 7 — resolve(𝒦_τ, 𝒢) = τ* ⟹ τ* ∈ 𝒯(𝒦_τ).

        Validates that a preserved/migrated τ* stays inside the declared
        capability space (Axiom X5 conformance at construction).
        """
        if node_id and node_id in tau.upstream:
            raise ValueError(f"τ* for {node_id}: self-referential upstream")
        if node_id and node_id in tau.downstream:
            raise ValueError(f"τ* for {node_id}: self-referential downstream")
        max_p = max(1, k_tau.constraint_envelope.max_parallel_edges)
        if len(tau.downstream) > max_p:
            raise ValueError(
                f"τ* for {node_id}: {len(tau.downstream)} downstream peers "
                f"exceed constraint envelope max_parallel_edges={max_p}")

    # ── Recall (Definition 16) ────────────────────────────────────────────

    def recall(self, entity: Any,
               declaration: Optional[dict[str, Any] | IPPDefinition] = None,
               graph_context: Optional[dict[str, Any]] = None,
               rewire: bool = False,
               channels: Optional[dict[str, tuple[Any, Any]]] = None) -> tuple:
        """recall(E_k, δ', [𝒢']) — re-construct channel k and swap.

        Channel-scoped (Definition 16): ONLY the channel owning
        ``entity`` is re-constructed; sibling channels and their
        lifecycles are untouched (Theorem 1c, I13, I14). The internal
        edges of the whole node are re-wired into the combined channel
        map (new channel + preserved siblings) so I^out / I^in and the
        intra-node routing table stay consistent (Step 6). Modes:
          • Object/Executor-initiated: ``declaration`` given — re-construct
            with the modified declaration.
          • Topology re-resolution (re-wiring, I11): ``rewire=True`` — the
            file is NEVER touched; a new τ*' is resolved against the new
            graph context 𝒢' and atomically swapped into Ξ'.
          • Coordinated: ``channels`` given — the live sibling map is
            passed through so internal wiring lands on the real peers.
        """
        self._recall_count += 1
        channel_id = getattr(entity, "channel_id", "default")
        if isinstance(entity, IPPObject):
            handler = entity.handler
            old_executor = entity.executor
            o_cls = type(entity)
        else:
            handler = entity.object.handler if entity.object else None
            old_executor = entity
            o_cls = type(entity.object) if entity.object else IPPObject

        if declaration is None:
            new_definition = old_executor.definition
        elif isinstance(declaration, IPPDefinition):
            new_definition = declaration
        else:
            new_definition = IPPDefinition.from_dict(copy.deepcopy(declaration))
        if not new_definition.has_channel(channel_id):
            raise ValueError(
                f"{new_definition.node_id}: recalled channel {channel_id!r} "
                f"not declared in δ' (channels: {new_definition.channel_ids})")

        # Re-wiring mode: preserve the declaration, re-resolve τ* only.
        realized = None
        if rewire:
            k_tau = new_definition.channel(channel_id).ipp_executor \
                .edge_capabilities
            realized = self.resolve(k_tau, graph_context or {},
                                    new_definition.node_id,
                                    channel_id=channel_id)
            logger.info("Γ re-resolved τ* for %s/%s (recall #%d): D*=%s",
                        new_definition.node_id, channel_id,
                        self._recall_count, realized.downstream)

        # Build a MINIMAL single-channel definition so Γ constructs ONLY
        # channel k (siblings untouched — I14). Internal edges are
        # re-wired afterwards over the full live channel map (Step 6).
        minimal = IPPDefinition(
            node_id=new_definition.node_id,
            channels=[new_definition.channel(channel_id)],
            internal_topology=InternalTopology(),
            schema_uri=new_definition.schema_uri,
            ipp_version=new_definition.ipp_version)
        peers, _ = self.construct_all(
            minimal, dispatcher=(old_executor._dispatcher
                                 if hasattr(old_executor, "_dispatcher")
                                 else None),
            graph_context=graph_context,
            realized_topology=realized,
            realized_channel_id=channel_id,
            handlers={channel_id: handler},
            object_classes={channel_id: o_cls},
            executor_classes={channel_id: type(old_executor)})
        new_obj, new_ex = peers[channel_id]

        # Atomic swap — the old channel pair is retired, the new is active.
        if old_executor.object is not None:
            try:
                old_executor.object.drain()
            except RuntimeError:
                pass
        new_obj.generation = new_ex.generation = self._recall_count

        # Step 6 — re-wire internal edges across the WHOLE node: the new
        # channel plus the preserved siblings (I^out / I^in + routing
        # tables must reference the live executors).
        peer_map = dict(channels or {})
        peer_map[channel_id] = (new_obj, new_ex)
        try:
            self._wire_internal(new_definition, peer_map)
        except ValueError as exc:
            # The new declaration's internal topology must be valid; a
            # rejected re-wire leaves the new channel pair un-wired but
            # still functional (open internal ports).
            logger.warning("%s/%s: internal re-wire after recall failed: %s",
                           new_definition.node_id, channel_id, exc)
        return new_obj, new_ex

    def recall_internal(self, definition: IPPDefinition,
                        internal_topology: InternalTopology,
                        peers: dict[str, tuple[Any, Any]]) -> InternalTopology:
        """Internal topology re-spec (§8.3, Definition 16).

        Γ(F[internal_topology ← E_int']) — the internal edges are
        atomically re-wired into ALL executors' routing tables (I^out /
        I^in). External wiring, guardrails and handlers are untouched;
        the Json File is never edited by this operation (I11 — the
        caller decides whether to persist the new declaration).
        """
        self._recall_count += 1
        saved = definition.internal_topology
        definition.internal_topology = internal_topology
        try:
            # Validate the new topology (I15–I17) and re-wire.
            defn_dict = definition.to_dict()
            violations = validate_internal_topology(defn_dict)
            if violations:
                raise ValueError(
                    f"{definition.node_id}: internal re-spec rejected — "
                    f"{violations[0]}")
            wired = self._wire_internal(definition, peers)
            for cid, (_, ex) in peers.items():
                ex.audit_resolution(ex.realized_topology or
                                    RealizedTopology(), rewire=True)
            logger.info("Γ re-wired internal topology for %s: %d edges",
                        definition.node_id, len(internal_topology.edges))
            return wired
        finally:
            definition.internal_topology = saved

    def __repr__(self) -> str:  # pragma: no cover
        return (f"IPPConstructor(agent={self.agent is not None}, "
                f"constructed={self._construct_count}, "
                f"recalls={self._recall_count}, "
                f"resolutions={self._resolution_count})")
