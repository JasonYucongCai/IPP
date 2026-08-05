# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""LLMs/ipp_object.py — IPP v0.2.3 IPP Object (llms.api router node)

The LLM gateway node constructed from LLMs/ipp.json:

    LLMs/ipp.json ──► Γ (IPPConstructor) ──► (Ω, Ξ) for llms.api

Ω = the gateway process: routes provider operations to the provider IPP
nodes (llms.deepseek, llms.grok), aggregates provider discovery, and
exposes the IPP-backed LLM client (IPPProvider) used by the engines.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable, Optional

from ipp.constructor import IPPConstructor
from ipp.datatypes import IPPDefinition
from ipp.object import IPPObject
from ipp.schema import load_definition_file

NODE_ID = "llms.api"
_JSON_PATH = Path(__file__).resolve().parent / "ipp.json"


class LLMsAPIIPPObject(IPPObject):
    """Ω of the llms.api router node (constructed from ipp.json)."""

    def __init__(self, definition: IPPDefinition,
                 constructor: Optional[IPPConstructor] = None,
                 handler: Optional[Callable] = None):
        if handler is None:
            from LLMs.ipp_executor import _handler
            handler = _handler
        super().__init__(definition, handler=handler,
                         constructor=constructor)


# Module-level singleton — the folder's constructed IPP Object.
_OBJECT: Optional[LLMsAPIIPPObject] = None
_object_lock = threading.Lock()


def get_ipp_object() -> LLMsAPIIPPObject:
    """Construct (once) the folder's IPP Object from its ipp.json."""
    global _OBJECT
    with _object_lock:
        if _OBJECT is None:
            definition = load_definition_file(_JSON_PATH)
            obj, _ = IPPConstructor().construct(
                definition, object_cls=LLMsAPIIPPObject,
                base_path=str(_JSON_PATH.parent))
            _OBJECT = obj
        return _OBJECT
