# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""tools/ipp_object.py — IPP v0.2.3 IPP Object (tools.mcp router node)

The MCP router node constructed from tools/ipp.json:

    tools/ipp.json ──► Γ (IPPConstructor) ──► (Ω, Ξ) for tools.mcp

Ω = the tool gateway process: routes every tool operation to the owning
toolset IPP node (ownership-based), aggregates tool catalogs, and
exposes the registry access functions.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable, Optional

from ipp.constructor import IPPConstructor
from ipp.datatypes import IPPDefinition
from ipp.object import IPPObject
from ipp.schema import load_definition_file

NODE_ID = "tools.mcp"
_JSON_PATH = Path(__file__).resolve().parent / "ipp.json"


class ToolsMCPIPPObject(IPPObject):
    """Ω of the tools.mcp router node (constructed from ipp.json)."""

    def __init__(self, definition: IPPDefinition,
                 constructor: Optional[IPPConstructor] = None,
                 handler: Optional[Callable] = None):
        if handler is None:
            from tools.ipp_executor import _handler
            handler = _handler
        super().__init__(definition, handler=handler,
                         constructor=constructor)


# Module-level singleton — the folder's constructed IPP Object.
_OBJECT: Optional[ToolsMCPIPPObject] = None
_object_lock = threading.Lock()


def get_ipp_object() -> ToolsMCPIPPObject:
    """Construct (once) the folder's IPP Object from its ipp.json."""
    global _OBJECT
    with _object_lock:
        if _OBJECT is None:
            definition = load_definition_file(_JSON_PATH)
            obj, _ = IPPConstructor().construct(
                definition, object_cls=ToolsMCPIPPObject,
                base_path=str(_JSON_PATH.parent))
            _OBJECT = obj
        return _OBJECT
