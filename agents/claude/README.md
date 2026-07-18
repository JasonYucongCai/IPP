# agents/claude/ — Claude Agent Engine (Anthropic Claude Code Port)

## Purpose

A Python port of Anthropic's Claude Code CLI agent. Integrated into the IPP ACP/MCP
dispatch layer alongside Copilot, Codex, and Grok engines. Uses Claude Code's
architecture patterns: CLAUDE.md hierarchical memory, permission-gated tool dispatch,
tail-keep context compaction, and a 15-event hook system.

## Architecture

```
engine.py          ← ClaudeEngine: Claude Code agentic loop (PUBLIC interface)
definition.py      ← ClaudeDefinition, 8 toolset presets, 6 built-in agents
memory_claude.py   ← ClaudeMemorySystem: CLAUDE.md memory (user/project/local tiers)
permission.py      ← ClaudePermissionChecker: 6 execution safety modes
prompts.py         ← ClaudePromptBuilder: Claude Code style composable prompts
compaction.py      ← ClaudeCompactionEngine: tail-keep context compaction
hooks.py           ← ClaudeHookSystem: 15 event types, file discovery
commands.py        ← ClaudeCommandRegistry: slash commands (/help, /memory, /mode, etc.)
tool_bridge.py     ← ClaudeToolBridge: session-layer tool dispatch with filtering + MCP
```

## Key Classes

| Class | Role |
|-------|------|
| `ClaudeEngine` | Main agent — Claude Code tool-calling loop with permission gating and CLAUDE.md loading |
| `ClaudeDefinition` | Static config — toolset preset, permission mode, memory tiers, model override |
| `ClaudeMemorySystem` | Hierarchical CLAUDE.md memory across 3 tiers: user (~/.claude/), project (.claude/), local (.claude/CLAUDE.local.md) |
| `ClaudePermissionChecker` | Evaluates tool permissions against 6 modes: Default, AcceptEdits, Plan, Ask, Yolo, Bypass |
| `ClaudePromptBuilder` | Composable prompt sections: identity, permissions, toolsets, workspace, CLAUDE.md, modes |
| `ClaudeCompactionEngine` | Tail-keep compaction with quality gates and truncation |
| `ClaudeHookSystem` | Discovers & executes hooks from `~/.claude/hooks/` and `.claude/hooks/` |
| `ClaudeCommandRegistry` | Slash commands: /help, /clear, /memory, /mode, /model, /status, /tools, /hooks, /config |
| `ClaudeToolBridge` | Wraps ToolRegistry with allowlist/disallowlist filtering and MCP support |

## Public API

```python
from agents.claude import ClaudeEngine

# Default Claude engine (claude-full preset, 42 tools)
engine = ClaudeEngine()
engine.chat("Build a REST API")               # Returns final text
engine.chat_stream("Explain this code")        # Generator yielding ToolCallEvents

# From a preset
engine = ClaudeEngine.from_preset("claude-explore")   # 13 tools, ask mode
engine = ClaudeEngine.from_preset("claude-plan")      # 19 tools, plan mode
engine = ClaudeEngine.from_preset("claude-agent")     # 36 tools, agent mode
engine = ClaudeEngine.from_preset("claude-edit")      # 19 tools, edit mode
engine = ClaudeEngine.from_preset("claude-orchestrator")  # 12 tools

# Memory management
engine.memory.load_all()                      # Load CLAUDE.md from all tiers
engine.memory.save_tier("project", "# My Project\n...")

# Permission management
engine.permission.grant("shell_command")      # Grant session-scoped permission
engine.permission.revoke("shell_command")     # Revoke permission
```

## Permission Modes

| Mode | Read | Edit | Execute | Sub-agent | Description |
|------|------|------|---------|-----------|-------------|
| `default` | ✅ | 🔔 Ask | 🔔 Ask | 🔔 Ask | Standard safety |
| `accept_edits` | ✅ | ✅ | 🔔 Ask | 🔔 Ask | Auto-approve edits |
| `plan` | ✅ | ❌ | ❌ | ❌ | Planning only |
| `ask` | ✅ | ❌ | ❌ | ❌ | Analysis only |
| `yolo` | ✅ | ✅ | ✅ | ✅ | Full auto-approval |
| `bypass` | ✅ | ✅ | ✅ | ✅ | No permission checks |

## Toolset Presets

| Preset | Tools | Use Case |
|--------|-------|----------|
| `claude-full` | 44 | Full Claude toolset with web_search, web_fetch, fetch_webpage |
| `claude-explore` | 13 | Read-only codebase analysis |
| `claude-plan` | 19 | Planning without execution |
| `claude-agent` | 36 | Full agentic mode |
| `claude-edit` | 19 | Focused code editing |
| `claude-orchestrator` | 12 | Sub-agent coordination |
| `claude-minimal` | 10 | Absolute minimum |
| `claude-concise` | 10 | Faster responses, fewer tools |

## Web Tools with RSS Fallback

Claude's `web_fetch` tool automatically detects JavaScript-rendered sites (apnews.com,
reuters.com, bbc.com, etc.) and falls back to Google News RSS for headlines. The
`rewrite_url()` function in `tools/web_utils.py` maps 40+ JS-heavy sites to text-mode
or RSS alternatives.

## Dependencies

- `agents/claude/definition.py` — ClaudeDefinition, toolset presets
- `agents/claude/memory_claude.py` — ClaudeMemorySystem
- `agents/claude/permission.py` — ClaudePermissionChecker
- `agents/claude/prompts.py` — ClaudePromptBuilder
- `agents/claude/compaction.py` — ClaudeCompactionEngine
- `agents/claude/hooks.py` — ClaudeHookSystem
- `agents/claude/commands.py` — ClaudeCommandRegistry
- `agents/claude/tool_bridge.py` — ClaudeToolBridge
- `config.py` — Central configuration
- `LLMs/deepseek/` — LLM provider
- `tools/api.py` — ToolRegistry (MCP)
- `tools/web_utils.py` — Shared web utilities (JS detection, RSS fallback)
