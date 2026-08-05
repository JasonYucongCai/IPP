# agents/grok/ — Grok Agent Engine (SpaceXAI grok-build Port)

## Purpose

A comprehensive Python port of SpaceXAI's `grok` CLI/TUI agent runtime from the
[grok-build](https://github.com/XAI/grok-build) repository. The Grok engine
is a **pure Grok architecture** — fully integrated into the IPP ACP/MCP dispatch
layer alongside Copilot, Codex, and Claude engines.

## Architecture

```
engine.py          ← GrokEngine: main agentic loop (PUBLIC interface)
definition.py      ← AgentDefinition, 9 toolset presets, 7 built-in agents
goal.py            ← GoalManager: structured goals with token budgets
reminders.py       ← SystemReminderManager: TodoGate/TodoNudge
compaction.py      ← CompactionEngine: two-pass context compaction
permission.py      ← PermissionChecker: 6 execution safety modes
laziness.py        ← LazinessDetector: doom-loop detection & recovery
discovery.py       ← AgentDiscovery: .grok/agents/*.md scanner
prompts.py         ← GrokPromptBuilder: composable prompt sections
tool_bridge.py     ← ToolBridge: session-layer tool dispatch with MCP
hooks.py           ← HookDispatcher: 15 event types, file discovery
builder.py         ← AgentBuilder: 45 fluent with_*() methods
commands.py        ← SlashCommandRegistry + interjection parser
memory_dream.py    ← MemoryDream: periodic knowledge consolidation
```

## Key Classes

| Class | Role |
|-------|------|
| `GrokEngine` | Main agent — permission-gated tool-calling loop, laziness recovery, goal tracking |
| `AgentDefinition` | Static config — toolset preset, permission mode, prompt body, skill names |
| `GoalManager` | Tracks goals through lifecycle: Pending → InProgress → Verifying → Completed |
| `PermissionChecker` | Evaluates tool permissions against 6 modes: Default, AcceptEdits, Plan, Ask, Yolo, Custom |
| `LazinessDetector` | Detects repetitive responses, stuck tools, web retry loops; injects recovery nudges |
| `CompactionEngine` | Two-pass compaction: speculative summarization + final tail-keep merge |
| `ToolBridge` | Wraps ToolRegistry with allowlist/disallowlist filtering, MCP, and telemetry |
| `HookDispatcher` | Discovers & executes hooks from `~/.grok/hooks/` and `.grok/hooks/` |
| `AgentBuilder` | Fluent API to construct GrokEngine with 45 configuration options |
| `MemoryDream` | Background knowledge consolidation extracted from conversation history |

## Public API

```python
from agents.grok import GrokEngine, AgentBuilder

# Default Grok engine
engine = GrokEngine()
engine.chat("Build a REST API")              # Returns final text
engine.chat_stream("Explain this code")       # Generator yielding ToolCallEvents

# From a preset
engine = GrokEngine.from_preset("orchestrator")
engine = GrokEngine.from_preset("explore")
engine = GrokEngine.from_preset("plan")

# From a custom .grok/agents/*.md definition
engine = GrokEngine.from_discovery("my-agent", "/path/to/project")

# With the fluent builder
engine = (AgentBuilder()
    .with_name("custom-agent")
    .with_tools(["read_file", "write_file", "grep_search"])
    .with_permission_mode("accept_edits")
    .with_memory_enabled(True)
    .build())

# Goal management
engine.create_goal("Implement auth", token_budget=50000)
engine.get_goals_summary()

# Diagnostics
print(engine.get_diagnostics())
```

## Permission Modes

| Mode | Read | Edit | Execute | Sub-agent | Description |
|------|------|------|---------|-----------|-------------|
| `default` | ✅ | 🔔 Ask | 🔔 Ask | 🔔 Ask | Standard safety |
| `accept_edits` | ✅ | ✅ | 🔔 Ask | 🔔 Ask | Auto-approve edits |
| `plan` | ✅ | ❌ | ❌ | ❌ | Planning only |
| `ask` | ✅ | ❌ | ❌ | ❌ | Analysis only |
| `yolo` | ✅ | ✅ | ✅ | ✅ | Full auto-approval |
| `custom` | 🔔 | 🔔 | 🔔 | 🔔 | User-defined rules |

## Toolset Presets

| Preset | Tools | Use Case |
|--------|-------|----------|
| `grok-build` | All | Full-featured agent |
| `codex` | 15 | Codex-compatible mode |
| `explore` | 11 | Read-only codebase analysis |
| `plan` | 9 | Planning without execution |
| `orchestrator` | 9 | Sub-agent coordination |
| `concise` | 7 | Faster, lighter responses |
| `hashline` | 6 | Hashline-based workflow |
| `minimal` | 4 | Bare essentials |
| `ask` | 10 | Ask-only mode |

## Hook System

15 event types, file-based discovery, regex and exact-match matchers:

```json
// .grok/hooks/pre-commit.json
{
  "event": "PreToolUse",
  "matcher": ["shell_command"],
  "command": "echo 'About to run: ${GROK_HOOK_PAYLOAD}' | tee -a ~/.grok/audit.log"
}
```

Only `PreToolUse` can block execution (exit code 2 = deny). All other events are fire-and-forget.

## Dependencies

- `agents/grok/definition.py` — AgentDefinition, toolset presets
- `agents/grok/goal.py` — GoalManager
- `agents/grok/reminders.py` — SystemReminderManager
- `agents/grok/compaction.py` — CompactionEngine
- `agents/grok/permission.py` — PermissionChecker
- `agents/grok/laziness.py` — LazinessDetector
- `agents/grok/prompts.py` — GrokPromptBuilder
- `agents/grok/tool_bridge.py` — ToolBridge
- `config.py` — Central configuration
- `LLMs/deepseek/` — LLM provider
- `tools/api.py` — ToolRegistry
