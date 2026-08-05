# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/__init__.py — Grok Agent System (Pure Grok — no Copilot dependencies)

Ported from SpaceXAI's grok-build Rust codebase.

ALL modules are Grok-native:
  - GrokEngine: agentic loop with permission-gated tool dispatch
  - AgentDefinition: YAML/markdown-based config, 8 toolset presets, 7 built-in agents
  - GoalManager: structured goal tracking with token budgets & verification stages
  - SystemReminderManager: TodoGate/TodoNudge task discipline
  - CompactionEngine: two-pass context compaction with quality gates
  - PermissionChecker: 5 mode-based tool gating (Default/AcceptEdits/Plan/Yolo/Ask)
  - LazinessDetector: doom-loop detection with recovery nudge injection
  - AgentDiscovery: .grok/agents/*.md scanner with YAML frontmatter
  - GrokPromptBuilder: composable prompt sections with template placeholders
  - ToolBridge: session-layer tool dispatch with filtering, MCP, telemetry

Usage:
    from agents.grok import GrokEngine
    engine = GrokEngine()
    engine.chat("Build a REST API")
    engine = GrokEngine.from_preset("orchestrator")
    engine = GrokEngine.from_discovery("my-agent", "/path/to/project")
"""

from .engine import (
    GrokEngine, create_engine,
    ToolCallEvent, TurnContext, ApprovalDecision, AgentMode,
)
from .definition import (
    AgentDefinition, PermissionMode, ModelOverride, PromptMode,
    TemplateOverride, PromptAudience, CompletionRequirement,
    TOOLSET_PRESETS, get_toolset, list_toolsets,
    BUILTIN_AGENTS, get_builtin_agent, list_builtin_agents,
)
from .goal import GoalManager, Goal, GoalStatus, VerificationStage
from .reminders import (
    ReminderPolicy, SystemReminderManager,
    TodoNudgeConfig, TodoGateConfig,
)
from .compaction import (
    CompactionPolicy, CompactionEngine, CompactionStyle,
    CompactionItem, CompactionRole,
)
from .permission import (
    PermissionChecker, PermissionDecision, PermissionResult,
    SandboxProfile, SandboxConfig, classify_tool,
)
from .laziness import (
    LazinessDetector, LazinessConfig, LazinessLevel, LazinessSignal,
)
from .discovery import AgentDiscovery
from .prompts import (
    GrokPromptBuilder, build_grok_prompt, build_subagent_prompt,
)
from .tool_bridge import (
    ToolBridge, ToolCallRecord, BridgeConfig, create_tool_bridge,
)
from .hooks import (
    HookDispatcher, HookRegistry, HookRunner,
    HookEvent, HookSpec, HookMatcher, HookDecision, HookResult,
)
from .builder import AgentBuilder
from .commands import (
    SlashCommandRegistry, SlashCommand, create_default_registry,
    parse_interjections, strip_interjections, extract_bash_blocks,
)
from .memory_dream import MemoryDream, DreamConfig, DreamResult


__all__ = [
    # Engine
    "GrokEngine", "create_engine",
    "ToolCallEvent", "TurnContext", "ApprovalDecision", "AgentMode",
    # Definition
    "AgentDefinition", "PermissionMode", "ModelOverride", "PromptMode",
    "TemplateOverride", "PromptAudience", "CompletionRequirement",
    "TOOLSET_PRESETS", "get_toolset", "list_toolsets",
    "BUILTIN_AGENTS", "get_builtin_agent", "list_builtin_agents",
    # Goal
    "GoalManager", "Goal", "GoalStatus", "VerificationStage",
    # Reminders
    "ReminderPolicy", "SystemReminderManager",
    "TodoNudgeConfig", "TodoGateConfig",
    # Compaction
    "CompactionPolicy", "CompactionEngine", "CompactionStyle",
    "CompactionItem", "CompactionRole",
    # Permission
    "PermissionChecker", "PermissionDecision", "PermissionResult",
    "SandboxProfile", "SandboxConfig", "classify_tool",
    # Laziness
    "LazinessDetector", "LazinessConfig", "LazinessLevel", "LazinessSignal",
    # Discovery
    "AgentDiscovery",
    # Prompts
    "GrokPromptBuilder", "build_grok_prompt", "build_subagent_prompt",
    # Tool Bridge
    "ToolBridge", "ToolCallRecord", "BridgeConfig", "create_tool_bridge",
    # Hooks
    "HookDispatcher", "HookRegistry", "HookRunner",
    "HookEvent", "HookSpec", "HookMatcher", "HookDecision", "HookResult",
    # Builder
    "AgentBuilder",
    # Commands
    "SlashCommandRegistry", "SlashCommand", "create_default_registry",
    "parse_interjections", "strip_interjections", "extract_bash_blocks",
    # Memory Dream
    "MemoryDream", "DreamConfig", "DreamResult",
]
