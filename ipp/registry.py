# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
ipp/registry.py — IPP v0.2.3 Decentralized Node Registry

Each node folder owns its construction: the registry discovers the
folders' ``ipp.json`` files, imports the sibling ``ipp_object`` /
``ipp_executor`` modules, and binds the constructed peers. The registry
is the dispatch surface for τ (edge routing) and the fallback chain (ε)
— every hop through the topology is guarded and audited.

Responsibilities:
  • auto_register(root)     — discover + register every node under root
  • register_folder(path)   — register one node folder (idempotent)
  • execute(node, payload)  — dispatch through the node's Ξ envelope
  • construct(node)         — ensure (Ω, Ξ) are built, return Ω
  • hot_swap(node, defn)    — Γ recall with atomic replacement (I4)
  • get_node_info(node)     — runtime metadata incl. generation (I5)
"""

from __future__ import annotations

import importlib
import json
import logging
import threading
from pathlib import Path
from typing import Any, Optional

from ipp.constructor import IPPConstructor
from ipp.datatypes import ExecutionContext, ExecutionResult, IPPDefinition
from ipp.schema import discover_ipp_files, load_definition_file

logger = logging.getLogger("ipp.registry")

HARNESS_NODE = "platform.harness"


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
        its own ``ipp_object``/``ipp_executor`` modules.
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
            return count

    def register_node(self, node_id: str, definition: IPPDefinition,
                      obj: Any, ex: Any, folder: str,
                      json_path: str, base_path: str) -> str:
        """Register an already-constructed (Ω, Ξ) pair under ``node_id``.

        Used by folder modules and by the harness (platform.harness).
        Idempotent: first registration wins.
        """
        with self._lock:
            if node_id in self._nodes:
                return node_id
            ex.set_dispatcher(self.execute)
            ex.bind_object(obj)
            self._nodes[node_id] = {
                "node_id": node_id,
                "definition": definition,
                "object": obj,
                "executor": ex,
                "folder": folder,
                "json_path": json_path,
                "base_path": base_path,
                "generation": 0,
                "registered_at": _now(),
            }
            logger.info("registered node %s (folder=%s)", node_id, folder)
            return node_id

    def register_folder(self, folder: Path | str) -> str:
        """Register one node folder: imports its ipp_object module and
        binds the constructed (Ω, Ξ) pair into the registry.

        Topological registration (§7.5.3): after registering, the
        node's declared downstream peers (τ.D from ξ_decl) are
        registered too — the topology itself is the discovery
        mechanism, so registering any hub pulls in its leaves.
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
            top = self._top_folder(folder)
            self.register_node(
                node_id, definition, obj, ex, top,
                str(json_path), str(folder))
        # Downstream peers — registered outside the lock (re-entrant).
        for peer in definition.edge_topology.downstream:
            if not self.has_node(peer):
                peer_folder = self._folder_for_node(peer)
                if peer_folder is not None:
                    try:
                        self.register_folder(peer_folder)
                    except Exception as exc:  # pragma: no cover
                        logger.warning("downstream %s registration failed: %s",
                                       peer, exc)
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

    # ── Dispatch ──────────────────────────────────────────────────────────

    def execute(self, node_id: str, payload: dict[str, Any],
                context: Optional[ExecutionContext] = None,
                expected_checksum: str = "") -> ExecutionResult:
        """Dispatch through the node's Ξ guardrail envelope.

        Every hop is independently guarded and audited — a routed call
        produces a routing record (source node) + an execution record
        (destination node): complete chain of custody (§7.5.3).
        """
        ex = self.get_executor(node_id)
        return ex.execute(payload, context, expected_checksum)

    def construct(self, node_id: str) -> Any:
        """Ensure (Ω, Ξ) exist for the node; return Ω."""
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                raise KeyError(f"node not registered: {node_id!r} "
                               f"(run auto_register() first)")
            return node["object"]

    def get_executor(self, node_id: str) -> Any:
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                raise KeyError(f"node not registered: {node_id!r} "
                               f"(run auto_register() first)")
            return node["executor"]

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
        """Runtime metadata: definition, generation, Σ_Ω, Σ_Ξ, topology."""
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                raise KeyError(f"node not registered: {node_id!r}")
            ex = node["executor"]
            obj = node["object"]
            defn = node["definition"]
            return {
                "node_id": node_id,
                "folder": node["folder"],
                "definition": defn.to_dict(),
                "object": obj.snapshot() if obj else None,
                "runtime": ex.snapshot(),
                "topology": {"upstream": list(defn.edge_topology.upstream),
                             "downstream": list(defn.edge_topology.downstream)},
                "registered_at": node["registered_at"],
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
        """Γ recall: re-construct the pair with a modified declaration.

        Atomic: in-flight requests drain on the old executor; new
        requests route to the new executor. Generation advances (I5).
        """
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                raise KeyError(f"node not registered: {node_id!r}")
            old_ex = node["executor"]
            old_obj = node["object"]
            handler = old_obj.handler if old_obj is not None else None
            if isinstance(declaration, IPPDefinition):
                new_defn = declaration
            else:
                new_defn = IPPDefinition.from_dict(declaration)
            new_obj, new_ex = self.constructor.construct(
                new_defn, handler=handler,
                object_cls=type(old_obj) if old_obj is not None else None,
                executor_cls=type(old_ex),
                base_path=node.get("base_path"),
                dispatcher=self.execute)
            generation = node["generation"] + 1
            new_obj.generation = generation
            new_ex.generation = generation
            # Drain the old pair (in-flight completions allowed)
            if old_obj is not None:
                try:
                    old_obj.drain()
                except RuntimeError:
                    pass
            self._nodes[node_id] = {
                "node_id": node_id,
                "definition": new_defn,
                "object": new_obj,
                "executor": new_ex,
                "folder": node["folder"],
                "json_path": node["json_path"],
                "base_path": node["base_path"],
                "generation": generation,
                "registered_at": _now(),
            }
            logger.info("hot-swapped node %s → generation %d",
                        node_id, generation)
            return new_obj, new_ex

    def summary(self) -> dict[str, Any]:
        with self._lock:
            return {"total_nodes": len(self._nodes),
                    "constructed": sum(
                        1 for n in self._nodes.values()
                        if n["executor"] is not None),
                    "nodes": sorted(self._nodes),
                    "version": "0.2.3"}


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
