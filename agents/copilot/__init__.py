# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/copilot/__init__.py — Copilot agent (VS Code chat integration port)

Provides:
  - CodexEngine running the VS Code Copilot chat request flow
  - The chat protocol (parts, request/response models, tool invocation
    state machine) — protocol.py
  - The agent framework (@agent registry) — agents.py
  - The language model tools service (ToolSet, per-model filtering,
    confirmation gate) — tools_service.py
  - Tool confirmation (session grants) — confirmation_service.py
  - Built-in tools (todo/plan/ask/subagent/confirmation) — builtin_tools.py
  - The chat editing session (streaming edits, keep/undo) — edit_session.py
  - Prompt files (.instructions.md/.skill.md) — prompt_files.py
  - Modes + permission levels, request parsing, model selection

Usage:
    from agents.copilot import CodexEngine, create_engine
    engine = create_engine(mode="agent", autopilot=True)
    result = engine.chat("Build a REST API for a todo app")
"""

from .engine import (
    CodexEngine, create_engine,
    ToolCallEvent, TurnContext, ApprovalDecision, AgentMode,
)
from .prompt_assembler import PromptAssembler, PromptContext, CODEX_SYSTEM_PROMPT
from .hooks import HookSystem, HookContext, HookResult
from .autopilot import AutopilotController
from .summarizer import ContextSummarizer, SummaryResult

# ── VS Code chat integration modules ─────────────────────────────────
from .modes import (ChatModeKind, ChatPermissionLevel, ChatMode,
                    ChatModeInstructions, BUILTIN_MODES,
                    parse_permission_level)
from .protocol import (ChatMessage, ChatMessageRole, ChatRequestModel,
                       ChatResponseModel, ResponseModelState, TextPart,
                       ThinkingPart, ImagePart, ToolUsePart, ToolResultPart,
                       ToolInvocation, InvocationStateKind, ToolResult,
                       ToolConfirmationMessages, ConfirmedReason,
                       ToolConfirmKind, TodoList, TodoEntry,
                       message_to_openai_list, combination_key)
from .request_parser import (ParsedChatRequest, RequestPart,
                             parse_chat_request, get_prompt_text,
                             strip_agent_prefix)
from .model_selection import ChatModelSelection, get_model_selection
from .agents import (ChatAgentData, ChatAgentImplementation,
                     ChatAgentService, ChatAgentRequest, ChatAgentResult,
                     ChatAgentHistoryEntry, ChatAgentLocation,
                     ChatAgentMetadata, ChatAgentCommand,
                     ChatAgentAttachmentCapabilities, get_agent_service)
from .tools_service import (ToolData, ToolImpl, ToolSet, ToolSetForModel,
                            LanguageModelToolsService,
                            PreparedToolInvocation, tool_matches_model,
                            get_tools_service)
from .confirmation_service import ToolConfirmationService, ConfirmationAction
from .builtin_tools import (BuiltinToolState, PlanReviewState,
                            ElicitationState, register_builtin_tools)
from .edit_session import (ChatEditingSession, ModifiedFileEntry,
                           EntryState, StreamingEdits)
from .prompt_files import (PromptFileType, PromptHeader, ParsedPromptFile,
                           parse_prompt_file, find_prompt_files,
                           compute_automatic_instructions,
                           AutomaticInstructions)

__all__ = [
    # Engine (pre-port surface)
    "CodexEngine", "create_engine",
    "ToolCallEvent", "TurnContext", "ApprovalDecision", "AgentMode",
    # Legacy subsystems
    "PromptAssembler", "PromptContext", "CODEX_SYSTEM_PROMPT",
    "HookSystem", "HookContext", "HookResult",
    "AutopilotController",
    "ContextSummarizer", "SummaryResult",
    # Modes / permission
    "ChatModeKind", "ChatPermissionLevel", "ChatMode",
    "ChatModeInstructions", "BUILTIN_MODES", "parse_permission_level",
    # Protocol
    "ChatMessage", "ChatMessageRole", "ChatRequestModel",
    "ChatResponseModel", "ResponseModelState", "TextPart", "ThinkingPart",
    "ImagePart", "ToolUsePart", "ToolResultPart", "ToolInvocation",
    "InvocationStateKind", "ToolResult", "ToolConfirmationMessages",
    "ConfirmedReason", "ToolConfirmKind", "TodoList", "TodoEntry",
    "message_to_openai_list", "combination_key",
    # Request parser
    "ParsedChatRequest", "RequestPart", "parse_chat_request",
    "get_prompt_text", "strip_agent_prefix",
    # Model selection
    "ChatModelSelection", "get_model_selection",
    # Agents
    "ChatAgentData", "ChatAgentImplementation", "ChatAgentService",
    "ChatAgentRequest", "ChatAgentResult", "ChatAgentHistoryEntry",
    "ChatAgentLocation", "ChatAgentMetadata", "ChatAgentCommand",
    "ChatAgentAttachmentCapabilities", "get_agent_service",
    # Tools service
    "ToolData", "ToolImpl", "ToolSet", "ToolSetForModel",
    "LanguageModelToolsService", "PreparedToolInvocation",
    "tool_matches_model", "get_tools_service",
    # Confirmation
    "ToolConfirmationService", "ConfirmationAction",
    # Built-in tools
    "BuiltinToolState", "PlanReviewState", "ElicitationState",
    "register_builtin_tools",
    # Edit session
    "ChatEditingSession", "ModifiedFileEntry", "EntryState",
    "StreamingEdits",
    # Prompt files
    "PromptFileType", "PromptHeader", "ParsedPromptFile",
    "parse_prompt_file", "find_prompt_files",
    "compute_automatic_instructions", "AutomaticInstructions",
]
