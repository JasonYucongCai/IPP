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
"""chat_history/ipp_object.py — IPP v0.2.8 IPP Object (chat_history.persistence node)

The chat history folder as a first-class IPP node — constructed per
the formal definition (§7.1–§7.4):

    chat_history/ipp.json ──► Γ (IPPConstructor) ──► (Ω, Ξ) for chat_history.persistence

Ω = the persistence process: project/task management, scheduled task
execution, and conversation context management, under the linked
Executor's guardrail envelope.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable, Optional

from ipp.constructor import IPPConstructor
from ipp.datatypes import IPPDefinition
from ipp.object import IPPObject
from ipp.schema import load_definition_file

NODE_ID = "chat_history.persistence"
_JSON_PATH = Path(__file__).resolve().parent / "ipp.json"


class ChatHistoryIPPObject(IPPObject):
    """Ω of the chat_history.persistence node (constructed from ipp.json)."""

    def __init__(self, definition: IPPDefinition,
                 constructor: Optional[IPPConstructor] = None,
                 handler: Optional[Callable] = None,
                 channel_id: str = "default"):
        if handler is None:
            from chat_history.ipp_executor import _handler
            handler = _handler
        super().__init__(definition, handler=handler,
                         constructor=constructor,
                         channel_id=channel_id)


# Module-level singleton — the folder's constructed IPP Object.
_OBJECT: Optional[ChatHistoryIPPObject] = None
_object_lock = threading.Lock()


def get_ipp_object() -> ChatHistoryIPPObject:
    """Construct (once) the folder's IPP Object from its ipp.json."""
    global _OBJECT
    with _object_lock:
        if _OBJECT is None:
            definition = load_definition_file(_JSON_PATH)
            obj, _ = IPPConstructor().construct(
                definition, object_cls=ChatHistoryIPPObject,
                base_path=str(_JSON_PATH.parent))
            _OBJECT = obj
        return _OBJECT
