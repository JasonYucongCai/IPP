# agents/claude/ — Claude Agent Engine (Anthropic Claude Code Port)

## Purpose

A Python port of Anthropic's Claude Code CLI agent, verified against the
reference surface in `claude-code-main` (plugin payloads: `hooks/hooks.json`,
`agents/*.md`, `skills/*/SKILL.md`, `.claude-plugin/plugin.json`). Integrated
into the IPP ACP/MCP dispatch layer alongside Copilot, Codex, and Grok engines.

## Architecture

```
engine.py          ← ClaudeEngine: the Claude Code agentic loop (ALL hook events wired)
definition.py      ← ClaudeDefinition, toolset presets, built-in agents
memory_claude.py   ← ClaudeMemorySystem: CLAUDE.md memory (user/project/local tiers)
permission.py      ← ClaudePermissionChecker: 6 modes + settings.json rules
prompts.py         ← ClaudePromptBuilder: Claude Code style composable prompts
compaction.py      ← ClaudeCompactionEngine: tail-keep context compaction
hooks.py           ← ClaudeHookSystem: 15 event types, hooks.json plugin format,
                     if: matcher, asyncRewake, Stop block-and-continue protocol
commands.py        ← ClaudeCommandRegistry: slash commands + interjection parsing
tool_bridge.py     ← ClaudeToolBridge: session-layer tool dispatch with filtering + MCP
subagents.py       ← SubagentRuntime: agents/*.md definitions, isolated turns,
                     filtered tools, Subagent output format, SubagentStop feedback
skills.py          ← SkillLoader: skills/*/SKILL.md discovery + prompt catalog
transcript.py      ← TranscriptWriter: JSONL transcript (transcript_path for hooks)
settings.py        ← ClaudeSettingsLoader: .claude/settings.json permission rules
                     (Bash(glob) syntax, deny > allow > ask precedence)
```

## Workflow loop (what chat_stream does)

1. CLAUDE.md memory + SKILL.md catalog → system prompt
2. SessionStart + UserPromptSubmit hooks (UserPromptSubmit may inject
   `hookSpecificOutput.additionalContext`)
3. Slash commands → pre-compact (PreCompact/PostCompact hooks)
4. Loop: steer drain → rewake drain (asyncRewake) → compaction → LLM →
   permission check (settings rules + mode table) → PreToolUse hook →
   tool dispatch (bridge or sub-agent runtime) → PostToolUse hook
5. Completion: Stop hooks with the block-and-continue protocol (a hook
   returning `{"decision": "block", "reason": ...}` feeds the reason back
   as new input — the ralph-wiggum self-loop pattern, bounded by
   `MAX_STOP_BLOCKS`)

## Hook protocol (claude-code-main fidelity)

- **hooks.json plugin format**: `{"hooks": {"Event": [{"hooks": [{type,
  command, timeout, if, asyncRewake, rewakeMessage, rewakeSummary}],
  "matcher": "Edit|Write|..."}]}}`
- **`if:` advanced matcher**: `Bash(git commit:*)` — tool prefix + literal
  prefix up to `:` + glob suffix
- **Stop hooks**: stdin carries `transcript_path`; output
  `{"decision": "block", "reason": <continuation>, "systemMessage": ...}`
- **asyncRewake**: hooks run in the background; their output rewakes the
  conversation between rounds

## Control surface

```python
from agents.claude import ClaudeEngine

engine = ClaudeEngine.from_preset("claude")
engine.chat("Build a REST API")          # final text
engine.chat_stream("Explain this code")  # ToolCallEvent stream
engine.steer("use a class instead")      # drained between rounds
engine.abort()                           # interrupt the turn
engine.notify("idle")                    # Notification hooks
engine.run_subagent("code-explorer", "map the call graph")
engine.list_agents()
engine.compact()                         # manual compaction
```

## Tests

`python tests/test_claude_workflow_loop.py` — 52 offline checks covering the
if-matcher, hooks.json format, Stop block-and-continue, UserPromptSubmit
context injection, PreCompact/PostCompact, settings.json rules, permission
modes, sub-agents, skills, transcript, the engine loop, and steer/abort.
