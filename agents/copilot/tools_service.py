# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/copilot/tools_service.py — Language model tools service (VS Code port)

Port of:
  vscode-main/.../chat/common/tools/languageModelToolsService.ts
  vscode-main/.../chat/browser/tools/languageModelToolsService.ts (impl flow)

  IToolData           — static tool metadata (id, source, displayName,
                        modelDescription, inputSchema, models selectors)
  toolMatchesModel    — model-specific tool filtering
  ToolSet / ToolSetForModel — tool collections for one request
  ILanguageModelToolsService — registerTool, getTools(model),
                        createToolSet, invokeTool

invokeTool implements the REAL VS Code flow (browser impl, line 489):
  prepareToolInvocation → pre-tool-use hooks (allow/ask/deny) →
  auto-approval resolution (AutoApprove/Autopilot levels, pre-confirm
  actions) → if confirmationMessages.title ⇒ awaitConfirmation →
  execute IToolImpl.invoke → optional post-confirmation → IToolResult.

Headless behavior: when no interactive confirmation handler is
installed, a required confirmation is DENIED (model-visible) instead
of hanging — mirroring the codex/claude ports.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from agents.copilot.protocol import (ConfirmedReason, ToolConfirmationMessages,
                                     ToolInvocation, ToolResult,
                                     ToolConfirmKind,
                                     CONFIRMATION_NOT_NEEDED, DENIED)

logger = logging.getLogger("codex.tools_service")


# ══════════════════════════════════════════════════════════════════════════════
# Tool data — port of IToolData
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ToolData:
    """Port of IToolData."""
    id: str
    source: str = "internal"          # internal | extension | mcp | user
    display_name: str = ""
    model_description: str = ""
    user_description: str = ""
    input_schema: Optional[dict] = None
    models: list = field(default_factory=list)  # ILanguageModelChatSelector[]
    can_be_referenced_in_prompt: bool = False
    can_request_pre_approval: bool = False
    can_request_post_approval: bool = False
    tags: list = field(default_factory=list)
    tool_reference_name: str = ""

    def to_openai_schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.id,
                "description": self.model_description
                or self.display_name,
                "parameters": self.input_schema or {
                    "type": "object", "properties": {}},
            },
        }


def tool_matches_model(tool: ToolData, model_metadata: Optional[dict]) -> bool:
    """Port of toolMatchesModel — OR over `models` selectors."""
    if not tool.models or not model_metadata:
        return True
    return any(
        (not sel.get("id") or sel.get("id") == model_metadata.get("id"))
        and (not sel.get("vendor")
             or sel.get("vendor") == model_metadata.get("vendor"))
        and (not sel.get("family")
             or sel.get("family") == model_metadata.get("family"))
        and (not sel.get("version")
             or sel.get("version") == model_metadata.get("version"))
        for sel in tool.models)


# ══════════════════════════════════════════════════════════════════════════════
# Tool implementations
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class PreparedToolInvocation:
    """Port of IPreparedToolInvocation."""
    invocation_message: str = ""
    past_tense_message: str = ""
    confirmation_messages: Optional[ToolConfirmationMessages] = None
    tool_specific_data: Optional[dict] = None


class ToolImpl:
    """Port of IToolImpl."""

    def __init__(self,
                 invoke: Callable[..., ToolResult],
                 prepare: Optional[Callable[..., PreparedToolInvocation]] = None):
        self._invoke = invoke
        self._prepare = prepare

    def invoke(self, invocation: ToolInvocation,
               progress: Optional[Callable[[str, Optional[float]], None]] = None,
               token: Any = None) -> ToolResult:
        return self._invoke(invocation, progress, token)

    def prepare(self, invocation: ToolInvocation) -> PreparedToolInvocation:
        if self._prepare is None:
            return PreparedToolInvocation(
                invocation_message=f"Running {invocation.tool_display_name}",
                past_tense_message=f"Ran {invocation.tool_display_name}",
                confirmation_messages=None)
        return self._prepare(invocation)


# ══════════════════════════════════════════════════════════════════════════════
# Tool sets — port of ToolSet / ToolSetForModel
# ══════════════════════════════════════════════════════════════════════════════

class ToolSet:
    """Port of ToolSet."""

    def __init__(self, id: str = "", reference_name: str = "",
                 source: str = "internal"):
        self.id = id
        self.reference_name = reference_name
        self.source = source
        self._tools: list[ToolData] = []
        self._sets: list[ToolSet] = []

    def add_tool(self, tool: ToolData) -> "ToolSet":
        self._tools.append(tool)
        return self

    def add_tool_set(self, tool_set: "ToolSet") -> "ToolSet":
        self._sets.append(tool_set)
        return self

    def get_tools(self) -> list:
        tools = list(self._tools)
        for ts in self._sets:
            tools.extend(ts.get_tools())
        return tools


class ToolSetForModel:
    """Port of ToolSetForModel — filters per model metadata."""

    def __init__(self, tool_set: ToolSet, model_metadata: Optional[dict]):
        self._tool_set = tool_set
        self._model = model_metadata

    def get_tools(self) -> list:
        return [t for t in self._tool_set.get_tools()
                if tool_matches_model(t, self._model)]


# ══════════════════════════════════════════════════════════════════════════════
# The service — port of ILanguageModelToolsService + browser invokeTool
# ══════════════════════════════════════════════════════════════════════════════

class LanguageModelToolsService:
    """Registry + invocation of chat tools."""

    def __init__(self):
        self._tools: dict[str, ToolData] = {}
        self._implementations: dict[str, ToolImpl] = {}
        self._by_name: dict[str, str] = {}
        self._tool_sets: dict[str, ToolSet] = {}
        self._lock = threading.Lock()
        self._confirmation_handler: Optional[Callable] = None
        self._pre_tool_hooks: list = []          # fn(invocation) → allow|ask|deny
        self._permission_level = None            # ChatPermissionLevel
        self._invocations: dict[str, ToolInvocation] = {}
        self._on_invocation: Optional[Callable[[ToolInvocation], None]] = None

    # ── configuration (platform glue) ───────────────────────────────────

    def set_confirmation_handler(self, handler: Optional[Callable]) -> None:
        """Interactive confirm callback(invocation) → ConfirmedReason.

        None (default) → headless behavior: required confirmations are
        denied; auto-approve levels bypass entirely.
        """
        self._confirmation_handler = handler

    def set_permission_level(self, level) -> None:
        self._permission_level = level

    def add_pre_tool_hook(self, hook: Callable) -> None:
        self._pre_tool_hooks.append(hook)

    def set_invocation_listener(self, fn: Optional[Callable]) -> None:
        self._on_invocation = fn

    # ── registration ────────────────────────────────────────────────────

    def register_tool(self, data: ToolData,
                      implementation: Optional[ToolImpl] = None) -> None:
        """Port of registerTool(data, impl)."""
        with self._lock:
            self._tools[data.id] = data
            self._by_name[data.id] = data.id
            if data.tool_reference_name:
                self._by_name[data.tool_reference_name] = data.id
            if implementation is not None:
                self._implementations[data.id] = implementation

    def register_tool_set(self, tool_set: ToolSet) -> None:
        with self._lock:
            self._tool_sets[tool_set.id] = tool_set

    def create_tool_set(self, source: str, id: str,
                        reference_name: str = "") -> ToolSet:
        tool_set = ToolSet(id=id, reference_name=reference_name,
                           source=source)
        self.register_tool_set(tool_set)
        return tool_set

    # ── query ───────────────────────────────────────────────────────────

    def get_tool(self, tool_id: str) -> Optional[ToolData]:
        with self._lock:
            if tool_id in self._tools:
                return self._tools[tool_id]
            canonical = self._by_name.get(tool_id)
            return self._tools.get(canonical) if canonical else None

    def get_tools(self, model_metadata: Optional[dict] = None) -> list:
        """All tools, filtered by model selectors (getTools(model))."""
        with self._lock:
            tools = [t for t in self._tools.values()
                     if tool_matches_model(t, model_metadata)]
        return tools

    def get_openai_tool_defs(self,
                             model_metadata: Optional[dict] = None,
                             enabled_tools: Optional[dict] = None) -> list:
        """OpenAI-formatted schemas for the provider."""
        defs = []
        for tool in self.get_tools(model_metadata):
            if enabled_tools is not None:
                if tool.id not in enabled_tools:
                    continue
            defs.append(tool.to_openai_schema())
        return defs

    def tool_ids(self) -> set:
        with self._lock:
            return set(self._tools)

    # ── invocation ──────────────────────────────────────────────────────

    def begin_tool_call(self, *, tool_call_id: str, tool_id: str,
                        parameters: dict, request_id: str = "",
                        context: Optional[dict] = None,
                        ) -> ToolInvocation:
        """Port of beginToolCall — creates the invocation in Streaming state."""
        tool = self.get_tool(tool_id)
        display = tool.display_name if tool else tool_id
        invocation = ToolInvocation(
            call_id=tool_call_id, tool_id=tool_id, parameters=parameters,
            tool_display_name=display, context=context,
            request_id=request_id)
        self._invocations[tool_call_id] = invocation
        if self._on_invocation is not None:
            self._on_invocation(invocation)
        return invocation

    def invoke_tool(self, invocation: ToolInvocation,
                    count_tokens: Optional[Callable[[str], int]] = None,
                    progress: Optional[Callable[[str, Optional[float]], None]] = None,
                    token: Any = None) -> ToolResult:
        """Port of the browser invokeTool flow (line 489)."""
        tool = self.get_tool(invocation.tool_id)
        if tool is None:
            return ToolResult.text(
                f"[ERROR] Unknown tool '{invocation.tool_id}'", is_error=True)
        impl = self._implementations.get(invocation.tool_id)
        if impl is None:
            return ToolResult.text(
                f"[ERROR] No implementation for '{invocation.tool_id}'",
                is_error=True)

        # ── 1. prepareToolInvocation ─────────────────────────────────────
        prepared = impl.prepare(invocation)
        if prepared.confirmation_messages is not None:
            invocation.set_confirmation_messages(
                prepared.confirmation_messages)
        if prepared.tool_specific_data:
            invocation.tool_specific_data = prepared.tool_specific_data

        # ── 2. pre-tool-use hooks (allow/ask/deny) ───────────────────────
        hook_decision = self._run_pre_tool_hooks(invocation)
        if hook_decision == "deny":
            invocation.confirm(DENIED)
            return ToolResult.text(
                f"[DENIED] PreToolUse hook denied '{invocation.tool_id}'")

        # ── 3. auto-approval resolution (permission level) ───────────────
        auto_approved = self._is_auto_approved(invocation, hook_decision)

        # ── 4. confirmation gate ─────────────────────────────────────────
        needs_confirmation = (invocation.is_confirmation_pending
                              or hook_decision == "ask")
        if needs_confirmation and not auto_approved:
            confirmed = self._await_confirmation(invocation)
            if confirmed.is_denied:
                return ToolResult.text(
                    f"[DENIED] The user denied this tool call.")
        elif auto_approved:
            # AutoApprove/Autopilot: confirmation bypassed
            invocation.confirm(CONFIRMATION_NOT_NEEDED)
            invocation.start_execution()

        # ── 5. execute (Streaming → Executing) ───────────────────────────
        invocation.start_execution()
        try:
            result = impl.invoke(invocation, progress, token)
            if not isinstance(result, ToolResult):
                result = ToolResult.text(str(result))
            invocation.set_result(result)
            if result.confirm_results and result.tool_result_error is None:
                post = self._await_post_confirmation(invocation)
                if post.is_denied:
                    invocation.set_result(
                        ToolResult.text("[DENIED] The user rejected the "
                                        "tool result."))
            return invocation.result or result
        except Exception as e:
            logger.exception("tool %s crashed", invocation.tool_id)
            error_result = ToolResult.text(
                f"[ERROR] Tool '{invocation.tool_id}' crashed: {e}",
                is_error=True)
            invocation.set_result(error_result)
            return error_result

    def cancel_tool_calls_for_request(self, request_id: str) -> None:
        for invocation in list(self._invocations.values()):
            if invocation.request_id == request_id and \
                    not invocation.is_complete:
                invocation.cancel()

    # ── internal ────────────────────────────────────────────────────────

    def _run_pre_tool_hooks(self, invocation: ToolInvocation) -> str:
        decision = "allow"
        for hook in self._pre_tool_hooks:
            try:
                result = hook(invocation)
                if result in ("allow", "ask", "deny"):
                    if result == "deny":
                        return "deny"
                    if result == "ask":
                        decision = "ask"
            except Exception:
                logger.exception("pre-tool hook failed")
        return decision

    def _is_auto_approved(self, invocation: ToolInvocation,
                          hook_decision: str) -> bool:
        level = self._permission_level
        if level is None:
            return False
        if hasattr(level, "is_autopilot_level") and \
                level.is_autopilot_level():
            return True
        if hasattr(level, "is_auto_approve_level") and \
                level.is_auto_approve_level():
            return True
        return False

    def _await_confirmation(self, invocation: ToolInvocation
                            ) -> ConfirmedReason:
        """Resolve WaitingForConfirmation (awaitConfirmation port)."""
        handler = self._confirmation_handler
        if handler is None:
            # Headless: no way to ask — deny (safe default, never hang).
            logger.warning("tool %s requires confirmation; headless deny",
                           invocation.tool_id)
            invocation.confirm(DENIED)
            return DENIED
        try:
            confirmed = handler(invocation)
            if confirmed is None:
                invocation.confirm(DENIED)
                return DENIED
            if not isinstance(confirmed, ConfirmedReason):
                confirmed = ConfirmedReason(ToolConfirmKind.UserAction,
                                           selected_button=str(confirmed))
            invocation.confirm(confirmed)
            return confirmed
        except Exception as e:
            logger.exception("confirmation handler failed")
            invocation.confirm(DENIED)
            return DENIED

    def _await_post_confirmation(self, invocation: ToolInvocation
                                 ) -> ConfirmedReason:
        return self._await_confirmation(invocation)


# Module-level singleton
_tools_service: Optional[LanguageModelToolsService] = None
_service_lock = threading.Lock()


def get_tools_service() -> LanguageModelToolsService:
    global _tools_service
    with _service_lock:
        if _tools_service is None:
            _tools_service = LanguageModelToolsService()
        return _tools_service
