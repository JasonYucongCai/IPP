# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.

# ═══════════════════════════════════════════════════════════════════════════
# IPP v0.2.8 — THIS FILE REALIZES Ω (the Object) OF ONE NODE
# ═══════════════════════════════════════════════════════════════════════════
# Pipeline:  F (this folder's ipp.json) × 𝒢 ──► Γ (ipp/constructor.py)
#            ──► (Ω_k, Ξ_k) per channel — this module owns the Ω side.
#
# The Object owns the COMPUTATION layers of the ten-layer taxonomy
# (spec §7.1, Theorem 3): Λ1 Payload, Λ2 Metadata, Λ3 Control/Status,
# Λ4 Routing/Addressing, Λ6 Schema/Template — carried by the Ports
# declared in ipp.json. The ENFORCEMENT layers (Λ5 Integrity, Λ7
# Policy, Λ8 Provenance, Λ9 Error, Λ10 Topology) live in the sibling
# ipp_executor.py / ipp/executor.py.
#
# Pattern used here (the folder convention):
#   • a module-level singleton + lock → get_ipp_object() — the folder
#     owns construction; Γ is invoked once per process
#   • the class subclasses ipp.object.IPPObject and binds the folder's
#     handler H (from the sibling ipp_executor module) — H is the
#     node's core transformation: Payload × Context → Payload
#   • channel_id="default" — single-channel folders; multi-channel
#     nodes construct one object per channel (|I| = 2n + 1 peers)
#   • the registry discovers this file via register_folder()
# ═══════════════════════════════════════════════════════════════════════════
"""agents/ipp_object.py — IPP v0.2.8 IPP Object (agents.acp router node)

The ACP router node constructed from agents/ipp.json:

    agents/ipp.json ──► Γ (IPPConstructor) ──► (Ω, Ξ) for agents.acp

Ω = the ACP router process: discovers engines from the EngineRegistry,
resolves engine_id + mode + preset, and dispatches chat turns to the
four engine nodes (§7.4). The handler (H) is bound by Γ from the
sibling ipp_executor module — the folder's realization of the process.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable, Optional

from ipp.constructor import IPPConstructor
from ipp.datatypes import IPPDefinition
from ipp.object import IPPObject
from ipp.schema import load_definition_file

NODE_ID = "agents.acp"
_JSON_PATH = Path(__file__).resolve().parent / "ipp.json"


class AgentsACPHPObject(IPPObject):
    """Ω of the agents.acp router node (constructed from ipp.json)."""

    def __init__(self, definition: IPPDefinition,
                 constructor: Optional[IPPConstructor] = None,
                 handler: Optional[Callable] = None,
                 channel_id: str = "default"):
        if handler is None:
            from agents.ipp_executor import _handler
            handler = _handler
        super().__init__(definition, handler=handler,
                         constructor=constructor,
                         channel_id=channel_id)


# Module-level singleton — the folder's constructed IPP Object.
_OBJECT: Optional[AgentsACPHPObject] = None
_object_lock = threading.Lock()


def get_ipp_object() -> AgentsACPHPObject:
    """Construct (once) the folder's IPP Object from its ipp.json.

    Γ (the IPPConstructor) produces the pair (Ω, Ξ) and links them:
    Ω's executor is the folder's guardrail envelope (§7.3.3).
    """
    global _OBJECT
    with _object_lock:
        if _OBJECT is None:
            definition = load_definition_file(_JSON_PATH)
            obj, _ = IPPConstructor().construct(
                definition, object_cls=AgentsACPHPObject,
                base_path=str(_JSON_PATH.parent))
            _OBJECT = obj
        return _OBJECT
