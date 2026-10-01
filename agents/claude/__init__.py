# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/claude/__init__.py — Claude Code Agent System

Ported from: Anthropic's Claude Code CLI (TypeScript → Python)

ALL modules are Claude-native, following Claude Code's architecture:
  - ClaudeEngine: agentic loop with permission-gated tool dispatch
  - ClaudeDefinition: agent configuration, 8 toolset presets, 6 built-in agents
  - ClaudePermissionChecker: 6 mode-based tool gating (Default/AcceptEdits/Plan/Yolo/Ask/Custom)
  - ClaudePromptBuilder: Claude Code-style composable system prompts
  - ClaudeMemorySystem: CLAUDE.md hierarchical memory (user/project/local)
  - ClaudeCompactionEngine: context compaction with quality gates
  - ClaudeToolBridge: session-layer tool dispatch with filtering, MCP, telemetry
  - ClaudeHookSystem: 15 event types with PreToolUse blocking
  - ClaudeCommandRegistry: slash commands + interjection parsing

Usage:
    from agents.claude import ClaudeEngine
    engine = ClaudeEngine()
    engine.chat("Build a REST API")
    engine = ClaudeEngine.from_preset("claude-explore")
    engine = ClaudeEngine.from_preset("claude-plan")
"""

from .engine import (
    ClaudeEngine, create_engine,
    ToolCallEvent, TurnContext, ApprovalDecision, AgentMode,
)
from .definition import (
    ClaudeDefinition, PermissionMode, ModelOverride, PromptMode,
    PromptAudience, CompletionRequirement,
    CLAUDE_TOOLSET_PRESETS, get_toolset, list_toolsets,
    CLAUDE_BUILTIN_AGENTS, get_builtin_agent, list_builtin_agents,
)
from .permission import (
    ClaudePermissionChecker, PermissionDecision, PermissionResult,
    ClaudeSandboxProfile, ClaudeSandboxConfig, classify_tool,
)
from .prompts import (
    ClaudePromptBuilder, build_claude_prompt, build_subagent_prompt,
    CLAUDE_BASE_TEMPLATE, CLAUDE_SUBAGENT_TEMPLATE,
)
from .compaction import (
    ClaudeCompactionPolicy, ClaudeCompactionEngine, CompactionStyle,
    CompactionItem, CompactionRole,
)
from .tool_bridge import (
    ClaudeToolBridge, ToolCallRecord, BridgeConfig, create_claude_tool_bridge,
)
from .hooks import (
    ClaudeHookSystem, ClaudeHookRegistry, ClaudeHookRunner,
    HookEvent, HookSpec, HookMatcher, HookDecision, HookResult, IfMatcher,
)
from .commands import (
    ClaudeCommandRegistry, ClaudeCommand, create_default_registry,
    parse_interjections, strip_interjections,
)
from .memory_claude import (
    ClaudeMemorySystem, MemoryTier, MemoryEntry, MemoryConfig,
    CLAUDE_MD_FILENAME, load_claude_md, save_claude_md,
)
from .subagents import (
    SubagentDefinition, SubagentRegistry, SubagentRuntime,
    SubagentResult, SubagentRunConfig,
)
from .skills import Skill, SkillLoader
from .transcript import TranscriptWriter, load_transcript_messages
from .settings import (ClaudeSettings, ClaudeSettingsLoader, PermissionRule)

__all__ = [
    # Engine
    "ClaudeEngine", "create_engine",
    "ToolCallEvent", "TurnContext", "ApprovalDecision", "AgentMode",
    # Definition
    "ClaudeDefinition", "PermissionMode", "ModelOverride", "PromptMode",
    "PromptAudience", "CompletionRequirement",
    "CLAUDE_TOOLSET_PRESETS", "get_toolset", "list_toolsets",
    "CLAUDE_BUILTIN_AGENTS", "get_builtin_agent", "list_builtin_agents",
    # Permission
    "ClaudePermissionChecker", "PermissionDecision", "PermissionResult",
    "ClaudeSandboxProfile", "ClaudeSandboxConfig", "classify_tool",
    # Prompts
    "ClaudePromptBuilder", "build_claude_prompt", "build_subagent_prompt",
    "CLAUDE_BASE_TEMPLATE", "CLAUDE_SUBAGENT_TEMPLATE",
    # Compaction
    "ClaudeCompactionPolicy", "ClaudeCompactionEngine", "CompactionStyle",
    "CompactionItem", "CompactionRole",
    # Tool Bridge
    "ClaudeToolBridge", "ToolCallRecord", "BridgeConfig", "create_claude_tool_bridge",
    # Hooks
    "ClaudeHookSystem", "ClaudeHookRegistry", "ClaudeHookRunner",
    "HookEvent", "HookSpec", "HookMatcher", "HookDecision", "HookResult",
    "IfMatcher",
    # Commands
    "ClaudeCommandRegistry", "ClaudeCommand", "create_default_registry",
    "parse_interjections", "strip_interjections",
    # Memory
    "ClaudeMemorySystem", "MemoryTier", "MemoryEntry", "MemoryConfig",
    "CLAUDE_MD_FILENAME", "load_claude_md", "save_claude_md",
    # Sub-agents
    "SubagentDefinition", "SubagentRegistry", "SubagentRuntime",
    "SubagentResult", "SubagentRunConfig",
    # Skills
    "Skill", "SkillLoader",
    # Transcript
    "TranscriptWriter", "load_transcript_messages",
    # Settings
    "ClaudeSettings", "ClaudeSettingsLoader", "PermissionRule",
]
