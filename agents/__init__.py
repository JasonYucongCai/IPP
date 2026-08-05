# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
# Agents package — IPP v0.2.3 public surface
#
#   • Router node (agents.acp): ipp.json + ipp_object.py + ipp_executor.py
#   • Engine leaf nodes: agents/{claude,codex,copilot,grok}/ (own Ω + Ξ)
#   • Router facade (resolve_engine, list_engines, ...) → agents/ipp_executor.py
#   • EngineRegistry metadata → agents/registry.py
#   • Legacy classes → re-exported from the engine modules

from agents.registry import EngineRegistry, EngineInfo, get_engine_registry

from agents.ipp_executor import (
    ENGINE_DEFAULTS, ENGINE_NODES, ENGINE_EXECUTOR_MODULES,
    resolve_engine, create_engine,
    list_engines, get_engine_info, get_default_engine_id,
    ipp_definition, ipp_executor, execute_ipp, register_ipp,
)

# Legacy re-exports (from their engine modules)
from agents.codex import ToolCallEvent, ApprovalDecision, TurnContext
from agents.codex.engine import CodexEngine as CodexEngineLegacy
from agents.copilot.engine import CodexEngine as CodexEngineEnhanced
CodexEngine = CodexEngineEnhanced

# Grok / Claude types (optional — may be None if unavailable)
try:
    from agents.grok import (GrokEngine, create_grok_engine,
                             AgentDefinition, PermissionMode,
                             GoalManager, Goal, GoalStatus,
                             CompactionEngine, CompactionPolicy,
                             SystemReminderManager, ReminderPolicy)
except ImportError:
    GrokEngine = create_grok_engine = None
    AgentDefinition = PermissionMode = None
    GoalManager = Goal = GoalStatus = None
    CompactionEngine = CompactionPolicy = None
    SystemReminderManager = ReminderPolicy = None

try:
    from agents.claude import (ClaudeEngine, create_claude_engine,
                               ClaudeDefinition, ClaudePermissionChecker,
                               ClaudeMemorySystem, ClaudeCompactionEngine,
                               ClaudeHookSystem)
except ImportError:
    ClaudeEngine = create_claude_engine = None
    ClaudeDefinition = None
    ClaudePermissionChecker = None
    ClaudeMemorySystem = None
    ClaudeCompactionEngine = None
    ClaudeHookSystem = None

__all__ = [
    "EngineRegistry", "EngineInfo", "get_engine_registry",
    "CodexEngine", "create_engine",
    "ToolCallEvent", "ApprovalDecision", "TurnContext",
    "CodexEngineLegacy", "CodexEngineEnhanced",
    "ENGINE_DEFAULTS", "ENGINE_NODES", "ENGINE_EXECUTOR_MODULES",
    "resolve_engine", "list_engines", "get_engine_info",
    "get_default_engine_id",
    "GrokEngine", "create_grok_engine",
    "AgentDefinition", "PermissionMode",
    "GoalManager", "Goal", "GoalStatus",
    "CompactionEngine", "CompactionPolicy",
    "SystemReminderManager", "ReminderPolicy",
    "ClaudeEngine", "create_claude_engine",
    "ClaudeDefinition", "ClaudePermissionChecker",
    "ClaudeMemorySystem", "ClaudeCompactionEngine", "ClaudeHookSystem",
    # IPP v0.2.2
    "ipp_definition", "ipp_executor", "execute_ipp", "register_ipp",
]
