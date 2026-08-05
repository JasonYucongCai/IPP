# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""agents/ipp_object.py — IPP v0.2.3 IPP Object (agents.acp router node)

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
                 handler: Optional[Callable] = None):
        if handler is None:
            from agents.ipp_executor import _handler
            handler = _handler
        super().__init__(definition, handler=handler,
                         constructor=constructor)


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
