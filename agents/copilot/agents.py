# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/copilot/agents.py — Chat agent framework (VS Code port)

Port of vscode-main/.../chat/common/participants/chatAgents.ts:

  IChatAgentData              — static metadata of one @agent
  IChatAgentImplementation    — invoke(request, progress, history, token)
  IChatAgentRequest           — the request handed to the implementation
  IChatAgentHistoryEntry      — {request, response, result}
  ChatAgentService            — registry: registerAgent, invokeAgent,
                                getDefaultAgent(location, mode),
                                detectAgentOrCommand

Locations: Panel, EditorInline, Terminal — the default agent is resolved
per location and mode.
"""

from __future__ import annotations

import enum
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

logger = logging.getLogger("codex.agents")


class ChatAgentLocation(enum.Enum):
    Panel = "panel"
    EditorInline = "editor"
    Terminal = "terminal"
    Notebook = "notebook"


@dataclass
class ChatAgentAttachmentCapabilities:
    """Port of IChatAgentAttachmentCapabilities."""
    supports_file: bool = False
    supports_tool: bool = True
    supports_mcp: bool = True
    supports_image: bool = False
    supports_search_result: bool = False
    supports_instruction: bool = True
    supports_prompt_attachments: bool = False
    supports_hand_offs: bool = True


@dataclass
class ChatAgentMetadata:
    """Port of IChatAgentMetadata."""
    help_text_prefix: str = ""
    help_text_postfix: str = ""
    is_sticky: bool = False
    sample_request: str = ""
    followup_placeholder: str = ""


@dataclass
class ChatAgentCommand:
    """Port of IChatAgentCommand (agent slash command)."""
    name: str
    description: str = ""
    when: str = ""
    sample: str = ""


@dataclass
class ChatAgentData:
    """Port of IChatAgentData."""
    id: str
    name: str = ""
    full_name: str = ""
    description: str = ""
    is_default: bool = False
    is_core: bool = False
    can_access_previous_chat_history: bool = True
    locations: list = field(default_factory=lambda:
                            [ChatAgentLocation.Panel])
    modes: list = field(default_factory=list)      # ChatModeKind values
    metadata: ChatAgentMetadata = field(
        default_factory=ChatAgentMetadata)
    slash_commands: list = field(default_factory=list)
    capabilities: ChatAgentAttachmentCapabilities = field(
        default_factory=ChatAgentAttachmentCapabilities)
    disambiguation: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "fullName": self.full_name,
            "description": self.description,
            "isDefault": self.is_default,
            "locations": [l.value for l in self.locations],
            "modes": [m.value if hasattr(m, "value") else str(m)
                      for m in self.modes],
            "slashCommands": [c.name for c in self.slash_commands],
        }


@dataclass
class ChatAgentRequest:
    """Port of IChatAgentRequest."""
    request_id: str = ""
    agent_id: str = ""
    session_id: str = ""
    message: str = ""                      # prefix-stripped prompt
    command: Optional[str] = None
    variables: list = field(default_factory=list)
    location: ChatAgentLocation = ChatAgentLocation.Panel
    mode_kind: Optional[Any] = None
    user_selected_model_id: Optional[str] = None
    user_selected_tools: dict = field(default_factory=dict)
    mode_instructions: Optional[Any] = None
    permission_level: Optional[Any] = None
    working_directory: str = ""
    hooks: Optional[Any] = None
    sub_agent_invocation_id: Optional[str] = None
    sub_agent_name: Optional[str] = None
    parent_request_id: Optional[str] = None
    is_system_initiated: bool = False
    accepted_confirmation_data: list = field(default_factory=list)
    rejected_confirmation_data: list = field(default_factory=list)


@dataclass
class ChatAgentHistoryEntry:
    """Port of IChatAgentHistoryEntry."""
    request: ChatAgentRequest
    response: list = field(default_factory=list)
    result: Optional[dict] = None


@dataclass
class ChatAgentResult:
    """Port of IChatAgentResult."""
    error_details: Optional[dict] = None
    timings: Optional[dict] = None
    metadata: dict = field(default_factory=dict)
    details: str = ""
    next_question: Optional[dict] = None


ProgressCallback = Callable[[list], None]
AgentInvokeFn = Callable[
    [ChatAgentRequest, ProgressCallback, list, Any], Any]


class ChatAgentImplementation:
    """Port of IChatAgentImplementation."""

    def __init__(self, invoke: AgentInvokeFn,
                 provide_followups: Optional[Callable] = None,
                 provide_chat_title: Optional[Callable] = None,
                 provide_chat_summary: Optional[Callable] = None):
        self._invoke = invoke
        self._followups = provide_followups
        self._title = provide_chat_title
        self._summary = provide_chat_summary

    def invoke(self, request: ChatAgentRequest,
               progress: ProgressCallback,
               history: list, token: Any = None) -> Any:
        return self._invoke(request, progress, history, token)

    def provide_followups(self, request: ChatAgentRequest,
                          result: ChatAgentResult,
                          history: list) -> list:
        if self._followups is None:
            return []
        return self._followups(request, result, history)

    def provide_chat_title(self, history: list) -> Optional[str]:
        if self._title is None:
            return None
        return self._title(history)

    def provide_chat_summary(self, history: list) -> Optional[str]:
        if self._summary is None:
            return None
        return self._summary(history)


class ChatAgentService:
    """Port of ChatAgentService (participants/chatAgents.ts)."""

    AGENT_LEADER = "@"

    def __init__(self):
        self._agents: dict[str, ChatAgentData] = {}
        self._implementations: dict[str, ChatAgentImplementation] = {}
        self._lock = threading.Lock()

    # ── registration ────────────────────────────────────────────────────

    def register_agent(self, data: ChatAgentData,
                       implementation: Optional[ChatAgentImplementation] = None,
                       ) -> None:
        """Port of registerAgent + registerAgentImplementation."""
        with self._lock:
            self._agents[data.id] = data
            if implementation is not None:
                self._implementations[data.id] = implementation

    def register_dynamic_agent(self, data: ChatAgentData,
                               implementation: ChatAgentImplementation) -> None:
        self.register_agent(data, implementation)

    # ── query ───────────────────────────────────────────────────────────

    def get_agent(self, agent_id: str) -> Optional[ChatAgentData]:
        with self._lock:
            return self._agents.get(agent_id)

    def get_agents(self) -> list:
        with self._lock:
            return list(self._agents.values())

    def get_agents_by_name(self, name: str) -> list:
        with self._lock:
            return [a for a in self._agents.values()
                    if a.name == name or a.full_name == name]

    def has_agent(self, agent_id: str) -> bool:
        return agent_id in self._agents

    def agent_ids(self) -> set:
        with self._lock:
            return set(self._agents)

    def get_default_agent(self, location: ChatAgentLocation,
                          mode: Optional[Any] = None) -> Optional[ChatAgentData]:
        """Port of getDefaultAgent(location, mode)."""
        with self._lock:
            candidates = [a for a in self._agents.values()
                          if a.is_default and location in a.locations]
            if mode is not None:
                filtered = [a for a in candidates
                            if not a.modes or mode in a.modes]
                if filtered:
                    candidates = filtered
            return candidates[0] if candidates else None

    def get_contributed_default_agent(self, location: ChatAgentLocation
                                      ) -> Optional[ChatAgentData]:
        return self.get_default_agent(location)

    # ── invocation ──────────────────────────────────────────────────────

    def invoke_agent(self, agent_id: str, request: ChatAgentRequest,
                     progress: ProgressCallback,
                     history: list, token: Any = None) -> ChatAgentResult:
        """Port of invokeAgent — fires onWillInvokeAgent then impl.invoke."""
        implementation = self._implementations.get(agent_id)
        if implementation is None:
            return ChatAgentResult(
                error_details={"message": f"Unknown agent: {agent_id}"})
        request.agent_id = agent_id
        try:
            result = implementation.invoke(request, progress, history, token)
            if isinstance(result, ChatAgentResult):
                return result
            return ChatAgentResult(metadata={"value": result})
        except Exception as e:
            logger.exception("agent %s crashed", agent_id)
            return ChatAgentResult(error_details={"message": str(e)})

    def get_followups(self, agent_id: str, request: ChatAgentRequest,
                      result: ChatAgentResult, history: list) -> list:
        implementation = self._implementations.get(agent_id)
        if implementation is None:
            return []
        return implementation.provide_followups(request, result, history)

    def get_chat_title(self, agent_id: str, history: list) -> Optional[str]:
        implementation = self._implementations.get(agent_id)
        if implementation is None:
            return None
        return implementation.provide_chat_title(history)

    # ── detection ───────────────────────────────────────────────────────

    def detect_agent_or_command(
            self, message: str, *,
            location: ChatAgentLocation = ChatAgentLocation.Panel,
            mode: Optional[Any] = None) -> Optional[tuple]:
        """Port-lite of detectAgentOrCommand: explicit @agent only.

        Returns (agent, command) when the message starts with @agent.
        """
        from agents.copilot.request_parser import parse_chat_request
        parsed = parse_chat_request(message,
                                    known_agents=self.agent_ids())
        agent_part = parsed.agent_part
        if agent_part is None:
            return None
        agent = self.get_agent(agent_part.value)
        if agent is None:
            return None
        command = (parsed.subcommand_part.value
                   if parsed.subcommand_part else None)
        return agent, command


# Module-level singleton (the platform's one agent service)
_agent_service: Optional[ChatAgentService] = None
_service_lock = threading.Lock()


def get_agent_service() -> ChatAgentService:
    global _agent_service
    with _service_lock:
        if _agent_service is None:
            _agent_service = ChatAgentService()
        return _agent_service
