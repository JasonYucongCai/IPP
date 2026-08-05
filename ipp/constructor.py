# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
ipp/constructor.py — IPP v0.2.3 IPP Constructor (Γ — Independent Agent)

Definition 4: Γ ∈ A s.t. Γ ⊩ F ↝ (Ω, Ξ)

Γ is the independent agent responsible for the initial construction and
subsequent re-construction of Ω and Ξ. It reads F and produces the pair
(Ω, Ξ). Γ is not a pure function — its handler binding may incorporate
reasoning, code generation, or human judgment (§7.8.4, Theorem 4).

Construction protocol P_construct (§7.8.2):
  1. parse(ω_decl)                  — ω_decl = F.ipp_object
  2. construct Ω                    — ports, H bound, σ_Ω, γ_Ω embedded
  3. parse(ξ_decl)                  — ξ_decl = F.ipp_executor
  4. construct Ξ                    — ι, π, ρ, ε, τ instantiated, γ_Ξ embedded
  5. return (Ω, Ξ); Γ becomes dormant (Lemma 1)

Recall semantics (§7.8.3, Definition 10):
  recall(E, δ') := Γ(F[δ ← δ']) and atomic swap E ← E'

Invariant I8: Γ ⊄ F — Γ reads F as input but is structurally external.
"""

from __future__ import annotations

import copy
import logging
from pathlib import Path
from typing import Any, Callable, Optional, Type

from ipp.datatypes import IPPDefinition
from ipp.executor import IPPExecutor
from ipp.object import IPPObject
from ipp.schema import load_definition_file

logger = logging.getLogger("ipp.constructor")

AgentLike = Callable[[str], Optional[Callable]]   # Γ ∈ A — reasoning agent
HandlerLike = Callable[[dict, Any], Any]


class IPPConstructor:
    """Γ — constructs the runtime pair (Ω, Ξ) from F."""

    # A — the agent class membership is open: LLM / code-gen / human / λ.
    # ``agent`` may be any callable that turns a process.description into
    # a concrete handler (the λ case is the default: caller-provided).

    def __init__(self, agent: Optional[AgentLike] = None):
        self.agent = agent
        self._construct_count = 0
        self._recall_count = 0

    # ── The construction relation ⊩ ───────────────────────────────────────

    def construct(self, definition: IPPDefinition,
                  handler: Optional[HandlerLike] = None,
                  object_cls: Type[IPPObject] = IPPObject,
                  executor_cls: Type[IPPExecutor] = IPPExecutor,
                  base_path: Optional[str] = None,
                  dispatcher: Optional[Callable] = None) -> tuple:
        """P_construct — F ↝ (Ω, Ξ). Both peers are produced and linked.

        The handler binding is resolved in order:
          1. explicit ``handler`` argument (Γ ∈ A_λ — the v0.2.2 case),
          2. the bound agent (Γ ∈ A_LLM / A_code-gen — reasoning over
             ω_decl.process.description, Theorem 4),
          3. deferred — Ω runs with no handler until the folder binds it.
        """
        # Step 1 — parse ω_decl
        # Step 2 — construct Ω
        obj = object_cls(definition, handler=handler, constructor=self)
        obj.generation = self._construct_count
        # Step 3 — parse ξ_decl
        # Step 4 — construct Ξ (guards from ξ_decl; base_path for audit)
        ex = executor_cls(definition, obj=obj, constructor=self,
                          base_path=base_path)
        ex.generation = self._construct_count
        ex.bind_object(obj)
        if dispatcher is not None:
            ex.set_dispatcher(dispatcher)
        # Step 5 — activate; Γ becomes dormant (Lemma 1)
        obj.construct()
        ex.activate()
        self._construct_count += 1
        return obj, ex

    def construct_from_dict(self, definition: dict[str, Any],
                            handler: Optional[HandlerLike] = None,
                            object_cls: Type[IPPObject] = IPPObject,
                            executor_cls: Type[IPPExecutor] = IPPExecutor,
                            base_path: Optional[str] = None,
                            dispatcher: Optional[Callable] = None) -> IPPExecutor:
        """Construct from a raw definition dict; returns Ξ (convenience)."""
        _, ex = self.construct(IPPDefinition.from_dict(copy.deepcopy(definition)),
                               handler=handler, object_cls=object_cls,
                               executor_cls=executor_cls,
                               base_path=base_path, dispatcher=dispatcher)
        return ex

    def construct_from_file(self, path: Path | str,
                            handler: Optional[HandlerLike] = None,
                            object_cls: Type[IPPObject] = IPPObject,
                            executor_cls: Type[IPPExecutor] = IPPExecutor,
                            dispatcher: Optional[Callable] = None) -> IPPExecutor:
        """Construct from an IPP Json File; returns Ξ (convenience)."""
        path = Path(path)
        definition = load_definition_file(path)
        _, ex = self.construct(definition, handler=handler,
                               object_cls=object_cls,
                               executor_cls=executor_cls,
                               base_path=str(path.parent),
                               dispatcher=dispatcher)
        return ex

    # ── Recall (Definition 10) ────────────────────────────────────────────

    def recall(self, entity: Any,
               declaration: dict[str, Any] | IPPDefinition) -> tuple:
        """recall(E, δ') — re-construct with F[δ ← δ'] and swap E ← E'.

        The swapped pair keeps the same handler binding (the folder's
        realization of the process), preserving behavioral continuity.
        """
        self._recall_count += 1
        if isinstance(declaration, IPPDefinition):
            new_definition = declaration
        else:
            new_definition = IPPDefinition.from_dict(copy.deepcopy(declaration))

        # Preserve the peer that was NOT recalled (coordinated swap keeps
        # both consistent — §7.8.3).
        if isinstance(entity, IPPObject):
            handler = entity.handler
            old_executor = entity.executor
        else:
            handler = entity.object.handler if entity.object else None
            old_executor = entity

        new_obj, new_ex = self.construct(
            new_definition, handler=handler,
            object_cls=type(old_executor.object) if
            (old_executor.object is not None and
             isinstance(entity, IPPObject)) else IPPObject,
            executor_cls=type(old_executor),
            dispatcher=(old_executor._dispatcher
                        if hasattr(old_executor, "_dispatcher") else None))

        # Atomic swap — the old pair is retired, the new pair is active.
        if old_executor.object is not None:
            try:
                old_executor.object.drain()
            except RuntimeError:
                pass
        new_obj.generation = new_ex.generation = self._recall_count
        return new_obj, new_ex

    def __repr__(self) -> str:  # pragma: no cover
        return (f"IPPConstructor(agent={self.agent is not None}, "
                f"constructed={self._construct_count}, "
                f"recalls={self._recall_count})")
