# Agents package — agent architectures (lazy imports to avoid circular deps)
from agents.api import (
    EngineRegistry, EngineInfo, get_engine_registry,
    CodexEngine, create_engine,
    ToolCallEvent, ApprovalDecision, TurnContext,
)

# Grok types (lazy — may be None)
try:
    from agents.api import (
        GrokEngine, create_grok_engine,
        AgentDefinition, PermissionMode,
        GoalManager, Goal, GoalStatus,
        CompactionEngine, CompactionPolicy,
        SystemReminderManager, ReminderPolicy,
    )
except ImportError:
    GrokEngine = None
    create_grok_engine = None
    AgentDefinition = None
    PermissionMode = None
    GoalManager = None
    Goal = None
    GoalStatus = None
    CompactionEngine = None
    CompactionPolicy = None
    SystemReminderManager = None
    ReminderPolicy = None

__all__ = [
    "EngineRegistry", "EngineInfo", "get_engine_registry",
    "CodexEngine", "create_engine",
    "ToolCallEvent", "ApprovalDecision", "TurnContext",
    "GrokEngine", "create_grok_engine",
    "AgentDefinition", "PermissionMode",
    "GoalManager", "Goal", "GoalStatus",
    "CompactionEngine", "CompactionPolicy",
    "SystemReminderManager", "ReminderPolicy",
]
