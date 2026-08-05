# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""LLMs/deepseek/ipp_object.py — IPP v0.2.3 IPP Object (llms.deepseek provider node)

The deepseek provider folder as a first-class IPP node — constructed per
the formal definition (§7.1–§7.4):

    LLMs/deepseek/ipp.json ──► Γ (IPPConstructor) ──► (Ω, Ξ) for llms.deepseek

Ω = the DeepSeek V4 provider node: binds a DeepSeekProvider and executes
completions under the linked Executor's guardrail envelope.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable, Optional

from ipp.constructor import IPPConstructor
from ipp.datatypes import IPPDefinition
from ipp.object import IPPObject
from ipp.schema import load_definition_file

NODE_ID = "llms.deepseek"
_JSON_PATH = Path(__file__).resolve().parent / "ipp.json"


class DeepSeekIPPObject(IPPObject):
    """Ω of the deepseek provider node (constructed from ipp.json)."""

    def __init__(self, definition: IPPDefinition,
                 constructor: Optional[IPPConstructor] = None,
                 handler: Optional[Callable] = None):
        if handler is None:
            from LLMs.deepseek.ipp_executor import _handler
            handler = _handler
        super().__init__(definition, handler=handler,
                         constructor=constructor)


# Module-level singleton — the folder's constructed IPP Object.
_OBJECT: Optional[DeepSeekIPPObject] = None
_object_lock = threading.Lock()


def get_ipp_object() -> DeepSeekIPPObject:
    """Construct (once) the folder's IPP Object from its ipp.json."""
    global _OBJECT
    with _object_lock:
        if _OBJECT is None:
            definition = load_definition_file(_JSON_PATH)
            obj, _ = IPPConstructor().construct(
                definition, object_cls=DeepSeekIPPObject,
                base_path=str(_JSON_PATH.parent))
            _OBJECT = obj
        return _OBJECT
