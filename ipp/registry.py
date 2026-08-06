# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
ipp/registry.py — IPP v0.2.8 Decentralized Node Registry + Graph Context

Each node folder owns its construction: the registry discovers the
folders' ``ipp.json`` files, imports the sibling ``ipp_object`` /
``ipp_executor`` modules, and binds the constructed peers. The registry
is the dispatch surface for τ* (edge routing) and the fallback chain (ε)
— every hop through the topology is guarded and audited.

v0.2.8 — multi-channel registry: each registered node carries a channel
map ``{channel_id: (Ω_k, Ξ_k)}`` (|I| = 2n + 1 peers per node). The
registry is also the GRAPH CONTEXT 𝒢 (Definition 12, §3.2): it exposes
the registry 𝒩 (nodes with per-channel capability spaces and lifecycle
states), the candidate edge set ℰ_cand (compatible pairs), and the
supervisor intent 𝒫_sup. The Constructor Γ resolves each channel's
realized topology τ*_k against 𝒢 at construction (Invariant I10),
wires internal edges (Step 6, I15–I17), and re-wires through recall
(I11) — the Json Files never carry concrete external wiring (I9).

Responsibilities:
  • auto_register(root)     — discover + register every node under root
  • register_folder(path)   — register one node folder (idempotent)
  • graph_context()         — 𝒢 := (𝒩, ℰ_cand, 𝒫_sup) for Γ resolution
  • candidate_edges()       — ℰ_cand: mutually compatible node pairs
  • resolve_topologies()    — deployment wiring: Γ resolves/installs τ*_k
                              for every channel against 𝒢
  • execute(node, payload)  — dispatch through the node's default Ξ
  • execute_channel(node, channel, payload) — per-channel dispatch
  • construct(node)         — ensure (Ω, Ξ) are built, return default Ω
  • hot_swap(node, defn)    — Γ recall with atomic replacement (I4)
  • add_channel(node, ...)  — channel hot-add (§6.3 recall modes)
  • remove_channel(node, ch) — drain + destroy; drop incident internal
                               edges (I15 re-wire)
  • recall_internal(node, topo) — atomic internal re-spec for all
                               channels (§8.3)
  • get_node_info(node)     — runtime metadata incl. per-channel info
"""

from __future__ import annotations

import importlib
import json
import logging
import threading
from pathlib import Path
from typing import Any, Optional

from ipp.constructor import IPPConstructor
from ipp.datatypes import (ExecutionContext, ExecutionResult, IPPDefinition,
                           RealizedTopology)
from ipp.schema import discover_ipp_files, load_definition_file

logger = logging.getLogger("ipp.registry")

HARNESS_NODE = "platform.harness"

# Runtime topology state file — the realized topology τ* preserved from
# the v0.2.3 migration. This is Ξ runtime state (Invariants I9–I11),
# NEVER part of the IPP Json File.
TOPOLOGY_STATE_FILE = ".ipp_topology.json"


class IPPRegistry:
    """The decentralized node registry — one entry per IPP Json File."""

    def __init__(self) -> None:
        self._nodes: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()
        self.root: Optional[Path] = None
        self.constructor: IPPConstructor = IPPConstructor()

    # ── Registration ──────────────────────────────────────────────────────

    def auto_register(self, root: Optional[Path | str] = None) -> int:
        """Discover every ipp.json under ``root`` and register its node.

        The root-level ipp.json (platform.harness) is realized by the
        ipp package itself (ipp.api); every other folder registers via
        its own ``ipp_object``/``ipp_executor`` modules. After all
        nodes are registered, Γ resolves the deployment topology τ*
        for every node against the graph context (I10).
        """
        with self._lock:
            self.root = Path(root) if root else Path.cwd()
            discovered = discover_ipp_files(self.root)
            count = 0
            for json_path in discovered:
                try:
                    folder = json_path.parent
                    if folder == self.root:
                        # platform.harness — realized by ipp.api
                        from ipp.api import _register_harness
                        _register_harness(self, self.root)
                    else:
                        self.register_folder(folder)
                    count += 1
                except Exception as exc:  # pragma: no cover
                    logger.error("auto_register failed for %s: %s",
                                 json_path, exc)
            try:
                self.resolve_topologies()
            except Exception as exc:  # pragma: no cover
                logger.error("deployment topology resolution failed: %s", exc)
            return count

    def register_node(self, node_id: str, definition: IPPDefinition,
                      obj: Any, ex: Any, folder: str,
                      json_path: str, base_path: str,
                      channels: Optional[dict[str, tuple[Any, Any]]] = None
                      ) -> str:
        """Register a constructed channel peer set under ``node_id``.

        ``obj``/``ex`` are the default channel's peers (backward
        compatibility); ``channels`` maps every channel_id to its
        (Ω_k, Ξ_k) pair (v0.2.8 multi-channel). Used by folder modules
        and by the harness (platform.harness). Idempotent: first
        registration wins. If the folder carries a preserved
        realized-topology state file (from the v0.2.3 migration), it is
        installed into Ξ as the initial τ* — runtime state only, never
        part of F (Invariants I9–I11).
        """
        with self._lock:
            if node_id in self._nodes:
                return node_id
            ex.set_dispatcher(self.execute)
            ex.bind_object(obj)
            self._restore_topology_state(ex, base_path)
            chan_map = dict(channels or {})
            chan_map.setdefault(obj.channel_id, (obj, ex))
            self._nodes[node_id] = {
                "node_id": node_id,
                "definition": definition,
                "object": obj,
                "executor": ex,
                "channels": chan_map,
                "folder": folder,
                "json_path": json_path,
                "base_path": base_path,
                "generation": 0,
                "registered_at": _now(),
            }
            logger.info("registered node %s (folder=%s, %d channels)",
                        node_id, folder, len(chan_map))
            return node_id

    def _restore_topology_state(self, ex: Any, base_path: str) -> None:
        """Restore a preserved τ* state file into Ξ (migration path).

        The file lives next to the node folder (``.ipp_topology.json``),
        is validated against the capability space (Axiom X5), and is
        audited as a resolution event. Missing file → open topology.
        """
        try:
            state_path = Path(base_path) / TOPOLOGY_STATE_FILE
            if not state_path.exists():
                return
            data = json.loads(state_path.read_text(encoding="utf-8"))
            tau = RealizedTopology.from_dict(data)
            ex.install_topology(tau)
            ex.audit_resolution(tau, rewire=False)
            logger.info("restored τ* state for %s: D*=%s", ex.node_id,
                        tau.downstream)
        except Exception as exc:  # pragma: no cover
            logger.warning("topology state restore failed for %s: %s",
                           getattr(ex, "node_id", "?"), exc)

    def register_folder(self, folder: Path | str) -> str:
        """Register one node folder: imports its ipp_object module and
        binds the constructed channel peers into the registry.

        v0.2.8: registration is purely file-discovery-driven — the
        folder's Json File declares NO concrete external topology (I9);
        it declares its channels and optional internal topology (I15).
        External wiring is resolved later by Γ against the graph context
        via ``resolve_topologies()``.
        """
        folder = Path(folder)
        json_path = folder / "ipp.json"
        if not json_path.exists():
            raise FileNotFoundError(f"no ipp.json in {folder}")
        definition = load_definition_file(json_path)
        node_id = definition.node_id
        with self._lock:
            if node_id in self._nodes:
                return node_id
            mod = self._module_for(folder, "ipp_object")
            obj = mod.get_ipp_object()
            ex = obj.executor
            if ex is None:
                raise RuntimeError(f"{node_id}: folder executor not linked")
            # Strictness: the folder's constructed peers must be declared
            # in its own Json File (§2.1 — channels are file-determinable).
            if not definition.has_channel(obj.channel_id):
                raise ValueError(
                    f"{node_id}: folder object channel {obj.channel_id!r} "
                    f"not declared in {json_path.name} "
                    f"(channels: {definition.channel_ids})")
            # Multi-channel folders may expose the full peer set; the
            # single-pair case falls back to the default channel.
            channels = None
            if hasattr(mod, "get_ipp_channels"):
                try:
                    channels = dict(mod.get_ipp_channels())
                except Exception:  # pragma: no cover
                    channels = None
            if channels is None:
                channels = {obj.channel_id: (obj, ex)}
            undeclared = [cid for cid in channels
                          if not definition.has_channel(cid)]
            if undeclared:
                raise ValueError(
                    f"{node_id}: constructed channels {undeclared} not "
                    f"declared in {json_path.name} (§2.1)")
            top = self._top_folder(folder)
            self.register_node(
                node_id, definition, obj, ex, top,
                str(json_path), str(folder), channels=channels)
        return node_id

    def _folder_for_node(self, node_id: str) -> Optional[Path]:
        """Locate the folder owning a node_id via ipp.json discovery."""
        root = Path(self.root) if self.root is not None else Path.cwd()
        if not root.is_dir():
            return None
        for json_path in discover_ipp_files(root):
            try:
                data = json.loads(json_path.read_text(encoding="utf-8"))
            except Exception:  # pragma: no cover
                continue
            if data.get("node_id") == node_id:
                return json_path.parent
        return None

    def _module_for(self, folder: Path, module_name: str):
        # The import name derives from the folder's position relative to
        # the workspace root; when no root is registered yet (e.g. the
        # web server registering on first request), fall back to the
        # current working directory — which is on sys.path anyway.
        root = Path(self.root) if self.root is not None else Path.cwd()
        try:
            rel_parts = folder.resolve().relative_to(root.resolve()).parts
        except ValueError:
            try:
                rel_parts = folder.resolve().relative_to(
                    Path.cwd().resolve()).parts
            except ValueError:
                rel_parts = (folder.name,)
        if not rel_parts:
            raise RuntimeError(f"{folder}: root folder has no {module_name} "
                               f"module — use ipp.api (platform.harness)")
        name = ".".join(rel_parts + (module_name,))
        # The root must be importable (workspace root on sys.path)
        root_str = str(root)
        if root_str not in __import__("sys").path:
            __import__("sys").path.insert(0, root_str)
        return importlib.import_module(name)

    @staticmethod
    def _top_folder(folder: Path) -> str:
        """The top-level directory name under the workspace root."""
        return folder.name

    # ── Graph Context 𝒢 (Definition 12, §3.2) ─────────────────────────────

    @staticmethod
    def _node_class_of(defn: IPPDefinition) -> str:
        """The node's class for compatibility matching: its folder."""
        return defn.node_id.split(".")[0] if "." in defn.node_id \
            else defn.node_id

    @staticmethod
    def _class_match(declared: str, actual: str) -> bool:
        """Compatibility matching: 'any' matches everything."""
        if declared in ("any", "*", ""):
            return True
        return declared == actual

    def candidate_edges(self) -> list[dict[str, Any]]:
        """ℰ_cand — all mutually compatible (source, target) pairs.

        Two nodes are compatible when the source's capability space
        admits the target's node class downstream and the target's
        capability space admits the source's node class upstream.
        """
        with self._lock:
            pairs: list[dict[str, Any]] = []
            ids = sorted(self._nodes)
            for src in ids:
                src_defn = self._nodes[src]["definition"]
                src_class = self._node_class_of(src_defn)
                for dst in ids:
                    if src == dst:
                        continue
                    dst_defn = self._nodes[dst]["definition"]
                    dst_class = self._node_class_of(dst_defn)
                    down_ok = any(
                        self._class_match(c.node_class, dst_class)
                        for c in
                        src_defn.edge_capabilities.downstream_compatible)
                    up_ok = any(
                        self._class_match(c.node_class, src_class)
                        for c in
                        dst_defn.edge_capabilities.upstream_compatible)
                    if down_ok and up_ok:
                        pairs.append({"source": src, "target": dst})
            return pairs

    def graph_context(self) -> dict[str, Any]:
        """𝒢 := (𝒩, ℰ_cand, 𝒫_sup) — the deployment's graph context.

        𝒩  — the registry: nodes with per-channel capability spaces +
        lifecycle\n
        ℰ_cand — the candidate edge set (mutually compatible pairs)\n
        𝒫_sup — supervisor intent & edge policies (from the harness)\n
        Consulted by Γ for topology resolution (§3.2–3.3).
        """
        with self._lock:
            registry = {}
            for nid, node in self._nodes.items():
                ex = node["executor"]
                defn = node["definition"]
                channels = {}
                for cid, (_, cex) in (node.get("channels") or {}).items():
                    channels[cid] = {
                        "capabilities": defn.channel(cid).ipp_executor
                        .edge_capabilities.to_dict(),
                        "state": getattr(cex, "state", "unknown"),
                        "generation": getattr(cex, "generation", 0),
                    }
                registry[nid] = {
                    "node_class": self._node_class_of(defn),
                    "capabilities": defn.edge_capabilities.to_dict(),
                    "channels": channels,
                    "state": getattr(ex, "state", "unknown"),
                    "generation": node.get("generation", 0),
                }
            intent = {}
            harness = self._nodes.get(HARNESS_NODE)
            if harness is not None:
                intent = {
                    "prefer_upstream": [],
                    "prefer_downstream": [],
                    "preferred_routing": "unicast",
                    "source": HARNESS_NODE,
                }
            return {"registry": registry,
                    "candidates": self.candidate_edges(),
                    "intent": intent}

    def resolve_topologies(self) -> dict[str, Any]:
        """Deployment wiring (I10): Γ resolves τ*_k for every channel
        against 𝒢.

        This is Step 5 of the construction protocol executed at the
        deployment level: the same F, unchanged, is realized with the
        wiring that fits the live registry (Theorem 6). Each resolution
        is audited into the channel's provenance log (Λ8). Internal
        edges are re-wired (Step 6) so the node channel tables stay
        consistent.
        """
        g = self.graph_context()
        results = {}
        with self._lock:
            for nid, node in self._nodes.items():
                defn = node["definition"]
                channels = node.get("channels") or {}
                for cid, (_, ex) in channels.items():
                    # Nodes with a preserved τ* (migration state) keep it
                    # — re-resolution is a deliberate rewire event (I11).
                    if getattr(ex, "realized_topology", None) is not None:
                        tau = ex.realized_topology
                        results[f"{nid}/{cid}"] = {
                            "downstream": tau.downstream,
                            "upstream": tau.upstream,
                            "routing": tau.routing_rules.get(
                                "dispatch", "unicast"),
                            "preserved": True}
                        continue
                    k_tau = defn.channel(cid).ipp_executor.edge_capabilities
                    try:
                        tau = self.constructor.resolve(k_tau, g, nid,
                                                       channel_id=cid)
                        ex.install_topology(tau)
                        ex.audit_resolution(tau)
                        results[f"{nid}/{cid}"] = {
                            "downstream": tau.downstream,
                            "upstream": tau.upstream,
                            "routing": tau.routing_rules.get(
                                "dispatch", "unicast")}
                    except Exception as exc:  # pragma: no cover
                        logger.warning("resolve_topologies %s/%s failed: %s",
                                       nid, cid, exc)
                        results[f"{nid}/{cid}"] = {"error": str(exc)}
                # Step 6 — re-wire internal edges into channel tables.
                try:
                    self.constructor._wire_internal(defn, channels)
                except Exception as exc:  # pragma: no cover
                    logger.warning("internal wiring %s failed: %s", nid, exc)
        logger.info("deployment topology resolved for %d channels",
                    len(results))
        return results

    def rewire(self, node_id: str, channel_id: str = "",
               graph_context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """I11 — γ_Ξ ↝ Γ re-wiring: re-resolve τ*_k for one channel.

        The Json File is never edited; the new wiring is resolved
        against the (possibly updated) graph context and atomically
        swapped into Ξ_k. Defaults to the node's default channel.
        """
        ex = self.get_channel_executor(node_id, channel_id or "default")
        g = graph_context if graph_context is not None else self.graph_context()
        tau = ex.rewire(g)
        return {"node_id": node_id, "channel_id": ex.channel_id,
                "upstream": tau.upstream,
                "downstream": tau.downstream,
                "routing": tau.routing_rules.get("dispatch", "unicast"),
                "resolved_at": tau.resolved_at}

    # ── Internal topology operations (§6.3, §8.3 recall modes) ───────────

    def recall_internal(self, node_id: str,
                        internal_topology: dict[str, Any]) -> dict[str, Any]:
        """Internal topology re-spec — atomically re-wire E_int.

        Γ(F[internal_topology ← E_int']) — every channel's I^out / I^in
        is recomputed and installed (Invariant I15 re-validated). The
        Json File itself is never edited by this operation (I11).
        """
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                raise KeyError(f"node not registered: {node_id!r}")
            from ipp.datatypes import InternalTopology
            new_topo = InternalTopology.from_dict(internal_topology or {})
            wired = self.constructor.recall_internal(
                node["definition"], new_topo, node.get("channels") or {})
            return {"node_id": node_id,
                    "internal_edges": [e.to_dict() for e in wired.edges]}

    def add_channel(self, node_id: str,
                    declaration: dict[str, Any],
                    handler: Optional[Callable] = None,
                    internal_topology: Optional[dict[str, Any]] = None
                    ) -> dict[str, Any]:
        """Channel hot-add (§6.3): (Ω_{n+1}, Ξ_{n+1}) constructed by Γ.

        The new channel joins the node's channel map; optionally the
        internal topology is re-specified (updated E_int) atomically.
        """
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                raise KeyError(f"node not registered: {node_id!r}")
            from ipp.datatypes import (ChannelDeclaration, IPPDefinition,
                                       InternalTopology)
            defn = node["definition"]
            chan = ChannelDeclaration.from_dict(declaration)
            if not chan.channel_id:
                raise ValueError(f"{node_id}: channel declaration missing "
                                 f"channel_id (§2.1)")
            if defn.has_channel(chan.channel_id):
                raise ValueError(f"{node_id}: channel {chan.channel_id!r} "
                                 f"already exists")
            defn.channels.append(chan)
            if internal_topology is not None:
                defn.internal_topology = InternalTopology.from_dict(
                    internal_topology)
            channels = node.get("channels") or {}
            o_cls = type(node["object"]) if node["object"] is not None \
                else IPPObject
            e_cls = type(node["executor"]) if node["executor"] is not None \
                else IPPExecutor
            # Build ONLY the new channel (Definition 16 — channel
            # addition): siblings are never re-constructed or invalidated
            # (I14). Internal edges are wired afterwards across the live
            # map (Step 6).
            from ipp.datatypes import IPPDefinition as _IPPDefinition
            minimal = _IPPDefinition(
                node_id=defn.node_id,
                channels=[chan],
                internal_topology=InternalTopology(),
                schema_uri=defn.schema_uri,
                ipp_version=defn.ipp_version)
            peers, _ = self.constructor.construct_all(
                minimal, dispatcher=self.execute,
                graph_context=self.graph_context(),
                handlers={chan.channel_id: handler},
                object_classes={chan.channel_id: o_cls},
                executor_classes={chan.channel_id: e_cls})
            new_obj, new_ex = peers[chan.channel_id]
            channels[chan.channel_id] = (new_obj, new_ex)
            node["channels"] = channels
            # Step 6 — re-wire internal edges across the whole node using
            # the LIVE channel map (replaces any orphaned wiring).
            self.constructor._wire_internal(defn, channels)
            return {"node_id": node_id, "channel_id": chan.channel_id,
                    "generation": getattr(new_ex, "generation", 0),
                    "internal_edges": len(defn.internal_topology.edges)}

    def remove_channel(self, node_id: str, channel_id: str) -> dict[str, Any]:
        """Channel removal (§6.3): drain + destroy channel k; all
        internal edges incident on k are removed from the topology and
        the remaining channels are re-wired (I15)."""
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                raise KeyError(f"node not registered: {node_id!r}")
            if channel_id == "default":
                raise ValueError(f"{node_id}: cannot remove the default "
                                 f"channel (n ≥ 1 required, §2.1)")
            channels = node.get("channels") or {}
            if channel_id not in channels:
                raise KeyError(f"{node_id}: no channel {channel_id!r}")
            obj, ex = channels[channel_id]
            try:
                obj.drain()
            except RuntimeError:
                pass
            try:
                obj.retire()
            except RuntimeError:
                pass
            del channels[channel_id]
            defn = node["definition"]
            defn.channels = [c for c in defn.channels
                             if c.channel_id != channel_id]
            # Drop internal edges incident on the removed channel (R2/R3
            # re-validated) and re-wire the survivors.
            kept = [e for e in defn.internal_topology.edges
                    if e.from_channel_id != channel_id
                    and e.to_channel_id != channel_id]
            from ipp.datatypes import InternalTopology
            defn.internal_topology = InternalTopology(edges=kept)
            self.constructor._wire_internal(defn, channels)
            return {"node_id": node_id, "channel_id": channel_id,
                    "removed": True,
                    "internal_edges": len(kept)}

    # ── Dispatch ──────────────────────────────────────────────────────────

    def execute(self, node_id: str, payload: dict[str, Any],
                context: Optional[ExecutionContext] = None,
                expected_checksum: str = "") -> ExecutionResult:
        """Dispatch through the node's default-channel Ξ envelope.

        Every hop is independently guarded and audited — a routed call
        produces a routing record (source node) + an execution record
        (destination node): complete chain of custody (§7.5.3).
        """
        ex = self.get_executor(node_id)
        return ex.execute(payload, context, expected_checksum)

    def execute_channel(self, node_id: str, channel_id: str,
                        payload: dict[str, Any],
                        context: Optional[ExecutionContext] = None,
                        expected_checksum: str = "") -> ExecutionResult:
        """Dispatch through a SPECIFIC channel's Ξ envelope.

        The channel's own guardrails, audit log and topology are used
        (I12–I14). ``context.channel_id`` selects the channel when
        omitted.
        """
        ex = self.get_channel_executor(
            node_id, channel_id or (context.channel_id if context else "default"))
        return ex.execute(payload, context, expected_checksum)

    def construct(self, node_id: str) -> Any:
        """Ensure (Ω, Ξ) exist for the node; return the default Ω."""
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                raise KeyError(f"node not registered: {node_id!r} "
                               f"(run auto_register() first)")
            return node["object"]

    def get_executor(self, node_id: str) -> Any:
        """The node's default-channel executor (v0.2.8 compatibility)."""
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                raise KeyError(f"node not registered: {node_id!r} "
                               f"(run auto_register() first)")
            return node["executor"]

    def get_channel_executor(self, node_id: str, channel_id: str) -> Any:
        """The executor of a specific channel (Ξ_k)."""
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                raise KeyError(f"node not registered: {node_id!r} "
                               f"(run auto_register() first)")
            channels = node.get("channels") or {}
            pair = channels.get(channel_id)
            if pair is None:
                raise KeyError(f"{node_id}: no channel {channel_id!r} "
                               f"(channels: {sorted(channels)})")
            return pair[1]

    def get_channel_object(self, node_id: str, channel_id: str) -> Any:
        """The object of a specific channel (Ω_k)."""
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                raise KeyError(f"node not registered: {node_id!r}")
            channels = node.get("channels") or {}
            pair = channels.get(channel_id)
            if pair is None:
                raise KeyError(f"{node_id}: no channel {channel_id!r}")
            return pair[0]

    def list_channels(self, node_id: str) -> list[str]:
        """The channel_ids of a node (declared + constructed)."""
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                raise KeyError(f"node not registered: {node_id!r}")
            return sorted((node.get("channels") or {}).keys())

    def get_object(self, node_id: str) -> Any:
        return self.construct(node_id)

    def get_definition(self, node_id: str) -> IPPDefinition:
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                raise KeyError(f"node not registered: {node_id!r}")
            return node["definition"]

    def list_nodes(self) -> list[str]:
        with self._lock:
            return sorted(self._nodes)

    def get_node_ids_by_folder(self, folder: str) -> list[str]:
        """Node ids whose top-level folder is ``folder``."""
        with self._lock:
            return sorted(nid for nid, n in self._nodes.items()
                          if n["folder"] == folder)

    def get_node_info(self, node_id: str) -> dict[str, Any]:
        """Runtime metadata: definition, generation, Σ_Ω, Σ_Ξ, K_τ, τ*
        (per channel + default channel)."""
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                raise KeyError(f"node not registered: {node_id!r}")
            ex = node["executor"]
            obj = node["object"]
            defn = node["definition"]
            tau = getattr(ex, "realized_topology", None)
            channels = {}
            for cid, (cobj, cex) in (node.get("channels") or {}).items():
                ctau = getattr(cex, "realized_topology", None)
                channels[cid] = {
                    "object": cobj.snapshot() if cobj else None,
                    "runtime": cex.snapshot() if cex else None,
                    "capability_space": cex.capability_space.to_dict()
                    if cex else None,
                    "realized_topology": ctau.to_dict() if ctau else None,
                }
            return {
                "node_id": node_id,
                "folder": node["folder"],
                "definition": defn.to_dict(),
                "channels": sorted((node.get("channels") or {}).keys()),
                "internal_topology": defn.internal_topology.to_dict(),
                "object": obj.snapshot() if obj else None,
                "runtime": ex.snapshot(),
                "capability_space": defn.edge_capabilities.to_dict(),
                "realized_topology": tau.to_dict() if tau else None,
                "registered_at": node["registered_at"],
            }

    def get_channel_info(self, node_id: str, channel_id: str) -> dict[str, Any]:
        """Runtime metadata for ONE channel (Ω_k, Ξ_k)."""
        with self._lock:
            obj = self.get_channel_object(node_id, channel_id)
            ex = self.get_channel_executor(node_id, channel_id)
            tau = getattr(ex, "realized_topology", None)
            return {
                "node_id": node_id,
                "channel_id": channel_id,
                "object": obj.snapshot() if obj else None,
                "runtime": ex.snapshot() if ex else None,
                "capability_space": ex.capability_space.to_dict()
                if ex else None,
                "realized_topology": tau.to_dict() if tau else None,
            }

    def has_node(self, node_id: str) -> bool:
        with self._lock:
            return node_id in self._nodes

    def reset(self) -> None:
        with self._lock:
            self._nodes.clear()
            self.root = None

    # ── Hot swap (Invariant I4 / I5) ──────────────────────────────────────

    def hot_swap(self, node_id: str,
                 declaration: dict[str, Any] | IPPDefinition) -> tuple:
        """Γ recall: re-construct the node's channel peer set with a
        modified declaration.

        Atomic (coordinated recall, §6.3): in-flight requests drain on
        the old executors; new requests route to the new executors.
        Generation advances (I5). Internal edges are re-wired from the
        new declaration (Step 6).
        """
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                raise KeyError(f"node not registered: {node_id!r}")
            old_ex = node["executor"]
            old_obj = node["object"]
            if isinstance(declaration, IPPDefinition):
                new_defn = declaration
            else:
                new_defn = IPPDefinition.from_dict(declaration)
            old_channels = node.get("channels") or {}
            # Preserve per-channel handlers and peer classes (I5).
            handlers = {cid: cobj.handler
                        for cid, (cobj, _) in old_channels.items()
                        if cobj is not None and cobj.handler is not None}
            o_classes = {cid: type(cobj)
                         for cid, (cobj, _) in old_channels.items()
                         if cobj is not None}
            e_classes = {cid: type(cex)
                         for cid, (_, cex) in old_channels.items()}
            peers, _ = self.constructor.construct_all(
                new_defn, dispatcher=self.execute,
                base_path=node.get("base_path"),
                graph_context=self.graph_context(),
                handlers=handlers or None,
                object_classes=o_classes or None,
                executor_classes=e_classes or None)
            generation = node["generation"] + 1
            new_channels: dict[str, tuple[Any, Any]] = {}
            for cid, (nobj, nex) in peers.items():
                nobj.generation = generation
                nex.generation = generation
                new_channels[cid] = (nobj, nex)
            new_obj, new_ex = new_channels[new_defn.channels[0].channel_id]
            # Drain the old channel pair(s) (in-flight completions allowed)
            for cid, (cobj, _) in old_channels.items():
                if cobj is not None:
                    try:
                        cobj.drain()
                    except RuntimeError:
                        pass
            self._nodes[node_id] = {
                "node_id": node_id,
                "definition": new_defn,
                "object": new_obj,
                "executor": new_ex,
                "channels": new_channels,
                "folder": node["folder"],
                "json_path": node["json_path"],
                "base_path": node["base_path"],
                "generation": generation,
                "registered_at": _now(),
            }
            # Internal edges re-wired into the new channel tables (Step 6).
            self.constructor._wire_internal(new_defn, new_channels)
            logger.info("hot-swapped node %s → generation %d (%d channels)",
                        node_id, generation, len(new_channels))
            return new_obj, new_ex

    def summary(self) -> dict[str, Any]:
        with self._lock:
            return {"total_nodes": len(self._nodes),
                    "constructed": sum(
                        1 for n in self._nodes.values()
                        if n["executor"] is not None),
                    "total_channels": sum(
                        len(n.get("channels") or {}) for n in
                        self._nodes.values()),
                    "nodes": sorted(self._nodes),
                    "version": "0.2.8"}


# ── Module-level singleton ────────────────────────────────────────────────────

_REGISTRY: Optional[IPPRegistry] = None
_registry_lock = threading.Lock()


def get_registry() -> IPPRegistry:
    """The process-wide decentralized registry."""
    global _REGISTRY
    if _REGISTRY is None:
        with _registry_lock:
            if _REGISTRY is None:
                _REGISTRY = IPPRegistry()
    return _REGISTRY


def _now() -> str:
    from ipp.datatypes import utcnow
    return utcnow()
