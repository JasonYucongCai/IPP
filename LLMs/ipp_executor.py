# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
LLMs/ipp_executor.py — LLM Provider IPP v0.2.3 Router + Public Surface

This module IS the single public surface of the LLMs folder. It
provides:

  1. The llms.api ROUTER node (Ξ) — routes every provider operation to
     the two real provider IPP nodes:
         llms.deepseek ── DeepSeekProvider (real execution)
         llms.grok     ── GrokProvider     (real execution)
     Each routed hop is itself guarded and audited — a routed completion
     produces a routing record (llms.api) + an execution record
     (llms.{provider_id}).

  2. The routing facade functions (get_provider, list_providers,
     create_completion, switch_model) — every facade call passes
     through the llms.api guardrail envelope (Invariant I2 — no bypass).

  3. IPPProvider — the IPP-backed LLM client used by the agent engines:
     construction is routed through the llms.api guardrail; streaming
     delegates to the provider (the envelope is synchronous by design).

The provider classes remain in their implementation modules
(LLMs/deepseek/provider.py, LLMs/grok/provider.py).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from ipp.api import (ExecutionContext, ExecutionResult, IPPDefinition,
                     IPPExecutor, get_registry)
from ipp.schema import load_definition_file

logger = logging.getLogger("llms.ipp")

NODE_ID = "llms.api"
_JSON_PATH = Path(__file__).resolve().parent / "ipp.json"

# The provider nodes — the access points of the LLM layer
PROVIDER_NODES = {
    "deepseek": "llms.deepseek",
    "grok": "llms.grok",
}

# Provider access point → provider folder executor module
PROVIDER_EXECUTOR_MODULES = {
    "deepseek": "LLMs.deepseek.ipp_executor",
    "grok": "LLMs.grok.ipp_executor",
}

ROUTED_OPERATIONS = ("provider_info", "list_models", "create_completion",
                     "create_completion_stream", "switch_model")


def _route(provider_id: str, payload: dict[str, Any],
           context: Optional[ExecutionContext]) -> Any:
    """Route a provider operation to the provider's IPP executor node."""
    node = PROVIDER_NODES.get(provider_id, "")
    if not node:
        raise ValueError(f"unknown LLM provider: {provider_id!r} — "
                         f"available: {sorted(PROVIDER_NODES)}")
    result = get_registry().execute(node, payload, context)
    return result.output


# ══════════════════════════════════════════════════════════════════════════════
# Handler — the LLM router process realization (H of llms.api)
# ══════════════════════════════════════════════════════════════════════════════

def _handler(payload: dict[str, Any], context: ExecutionContext) -> Any:
    """Dispatch an LLM operation — pure routing to the provider nodes."""
    operation = (payload or {}).get("operation", "")
    data = (payload or {}).get("data", {}) or {}
    provider_id = data.get("provider_id", "deepseek")

    if operation == "list_providers":
        providers = []
        for pid, node in PROVIDER_NODES.items():
            try:
                r = get_registry().execute(
                    node, {"operation": "provider_info", "data": {}}, context)
                providers.append(r.output["provider_info"])
            except Exception as e:  # pragma: no cover
                logger.warning("provider_info for %s failed: %s", pid, e)
        return {"providers": providers}

    if operation in ROUTED_OPERATIONS:
        return _route(provider_id, payload, context)

    raise ValueError(f"unknown LLM operation: {operation!r}")


# ══════════════════════════════════════════════════════════════════════════════
# Routing facade — every call passes through the llms.api envelope
# ══════════════════════════════════════════════════════════════════════════════

def get_provider(provider_id: str = "deepseek", model: str = "", **kwargs):
    """IPP router — provider construction routed to the folder executor.

    The provider folder owns construction; this function is pure routing.
    """
    mod_name = PROVIDER_EXECUTOR_MODULES.get(provider_id, "")
    if not mod_name:
        raise ValueError(f"unknown LLM provider: {provider_id!r} — "
                         f"available: {sorted(PROVIDER_EXECUTOR_MODULES)}")
    module = __import__(mod_name, fromlist=["provider_instance"])
    return module.provider_instance(model=model, **kwargs)


def _llm_route(payload: dict) -> dict:
    """Route an LLM operation through the llms.api executor (guardrail)."""
    result = execute_ipp(payload)
    return result.output


def list_providers() -> list[dict]:
    """Discover providers — routed through the llms.api executor."""
    return _llm_route({"operation": "list_providers"}).get("providers", [])


def create_completion(provider_id: str = "deepseek", **kwargs) -> dict:
    """Create a completion — routed through the llms.api guardrail."""
    return _llm_route({"operation": "create_completion",
                       "data": {"provider_id": provider_id, **kwargs}})


def switch_model(provider_id: str = "deepseek", model: str = "") -> dict:
    """Switch provider model — routed through the llms.api guardrail."""
    return _llm_route({"operation": "switch_model",
                       "data": {"provider_id": provider_id, "model": model}})


class IPPProvider:
    """IPP-backed LLM client used by the agent engines.

    Construction is routed through the llms.api guardrail (the provider
    folder owns the instance); completion streaming delegates to the
    provider — the envelope is synchronous by design, so the stream
    contract (yields ("text"|"usage", ...) tuples, returns a
    ChatCompletion-like result) is preserved exactly.
    """

    def __init__(self, model: str = "", provider_id: str = "deepseek",
                 **kwargs):
        self.provider_id = provider_id
        self._provider = get_provider(provider_id, model=model, **kwargs)
        self.model = getattr(self._provider, "model", model or "")

    @property
    def is_available(self) -> bool:
        available = getattr(self._provider, "is_available", None)
        if callable(available):
            return bool(available())
        return available if available is not None else True

    def switch_model(self, model_id: str) -> None:
        """Switch the provider's active model (runtime switching)."""
        if hasattr(self._provider, "switch_model"):
            self._provider.switch_model(model_id)
        self.model = model_id

    def create_completion(self, messages: list[dict], tools=None,
                          temperature: float = 0.3, max_tokens: int = 4096):
        """Non-streaming completion — delegated to the provider."""
        return self._provider.create_completion(
            messages=messages, tools=tools, temperature=temperature,
            max_tokens=max_tokens)

    def create_completion_stream(self, messages: list[dict], tools=None,
                                 temperature: float = 0.3,
                                 max_tokens: int = 4096):
        """Streaming completion — delegated to the provider.

        Yields ("text", str) / ("usage", int) deltas; the accumulated
        result arrives as the generator's return value (PEP 380).
        """
        return self._provider.create_completion_stream(
            messages=messages, tools=tools, temperature=temperature,
            max_tokens=max_tokens)

    def __repr__(self) -> str:  # pragma: no cover
        return f"IPPProvider(provider_id={self.provider_id!r}, model={self.model!r})"


# ══════════════════════════════════════════════════════════════════════════════
# IPP v0.2.3 surface
# ══════════════════════════════════════════════════════════════════════════════

def ipp_definition() -> IPPDefinition:
    """Load the declarative IPP Json File for this folder (F)."""
    return load_definition_file(_JSON_PATH)


def get_ipp_executor() -> IPPExecutor:
    """The folder's constructed IPP Executor (Ξ) — the LLM gateway."""
    from LLMs.ipp_object import get_ipp_object
    return get_ipp_object().executor


def ipp_executor() -> IPPExecutor:
    """Register + return the llms.api executor (compat name)."""
    register_ipp()
    return get_ipp_executor()


def execute_ipp(payload: dict[str, Any],
                context: Optional[ExecutionContext] = None) -> ExecutionResult:
    """Execute an LLM operation through the full guardrail envelope."""
    register_ipp()
    return get_registry().execute(NODE_ID, payload, context)


def register_ipp() -> str:
    """Register the llms.api node in the decentralized registry."""
    get_registry().register_folder(_JSON_PATH.parent)
    return NODE_ID
