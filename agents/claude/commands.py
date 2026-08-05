# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/claude/commands.py — Claude Code Slash Commands & Interjections

Ported from: Anthropic Claude Code CLI command system (TypeScript → Python)

Provides:
  - Slash command handling (/help, /clear, /model, /mode, /memory, etc.)
  - Interjection parsing from model output
  - Claude-specific command behaviors
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional

logger = logging.getLogger("codex.claude.commands")


# ══════════════════════════════════════════════════════════════════════════════
# Slash Command Types
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ClaudeCommand:
    """A registered slash command."""
    name: str
    description: str
    handler: Callable[..., str]
    arg_count: int = 0
    aliases: list[str] = field(default_factory=list)
    hidden: bool = False


class ClaudeCommandRegistry:
    """Registry of slash commands for Claude engine.

    Commands:
      /help              — Show all commands
      /clear             — Clear conversation
      /compact           — Manually trigger context compaction
      /memory            — Show/update CLAUDE.md memory
      /mode              — Switch agent mode
      /model             — Switch model
      /reset             — Full reset
      /status            — Show session status
      /tools             — List available tools
      /hooks             — List loaded hooks
      /config            — Show configuration
      /quit              — Exit
    """

    def __init__(self):
        self._commands: dict[str, ClaudeCommand] = {}

    def register(self, cmd: ClaudeCommand) -> None:
        self._commands[cmd.name] = cmd
        for alias in cmd.aliases:
            self._commands[alias] = cmd

    def get(self, name: str) -> Optional[ClaudeCommand]:
        return self._commands.get(name.lstrip("/").lower())

    def list_visible(self) -> list[ClaudeCommand]:
        return [c for c in self._commands.values()
                if not c.hidden and c.name == c.aliases[0] if c.aliases
                or not c.hidden]

    def execute(self, input_text: str, context: dict) -> Optional[str]:
        """Parse and execute a slash command. Returns result or None."""
        if not input_text.startswith("/"):
            return None

        parts = input_text[1:].strip().split(maxsplit=1)
        cmd_name = parts[0].lower()
        args_str = parts[1] if len(parts) > 1 else ""

        cmd = self.get(cmd_name)
        if cmd:
            try:
                return cmd.handler(args_str, context)
            except Exception as e:
                return f"Command error: {e}"
        return f"Unknown command: /{cmd_name}. Type /help for available commands."


# ══════════════════════════════════════════════════════════════════════════════
# Default Command Handlers
# ══════════════════════════════════════════════════════════════════════════════

def _cmd_help(args: str, ctx: dict) -> str:
    registry = ctx.get("registry")
    if registry:
        cmds = registry.list_visible()
        lines = ["# Claude Commands", ""]
        for c in sorted(cmds, key=lambda x: x.name):
            lines.append(f"**/{c.name}** — {c.description}")
        return "\n".join(lines)
    return "No commands registered."


def _cmd_clear(args: str, ctx: dict) -> str:
    engine = ctx.get("engine")
    if engine:
        engine.reset()
    return "Conversation cleared. Fresh start!"


def _cmd_reset(args: str, ctx: dict) -> str:
    engine = ctx.get("engine")
    if engine:
        engine.reset()
    return "Full reset complete."


def _cmd_compact(args: str, ctx: dict) -> str:
    engine = ctx.get("engine")
    if engine and hasattr(engine, "compaction"):
        stats = engine.compaction.get_stats()
        return (
            f"# Compaction Stats\n"
            f"Count: {stats['compaction_count']}\n"
            f"Total chars saved: {stats['total_chars_saved']:,}\n"
            f"Enabled: {stats['policy']['enabled']}\n"
            f"Threshold: {stats['policy']['threshold_chars']:,} chars\n"
            f"\nUse `/compact now` to force compaction."
        )
    return "Compaction engine not available."


def _cmd_memory(args: str, ctx: dict) -> str:
    engine = ctx.get("engine")
    if not engine or not hasattr(engine, "memory"):
        return "Memory system not available."

    if not args:
        summary = engine.memory.get_summary()
        lines = ["# CLAUDE.md Memory", ""]
        for tier_name, info in summary.get("tiers", {}).items():
            exists = "✅" if info.get("exists") else "❌"
            lines.append(
                f"- **{tier_name}**: {exists} "
                f"({info.get('size_chars', 0):,} chars)"
            )
            if info.get("path"):
                lines.append(f"  `{info['path']}`")
        return "\n".join(lines)

    # /memory save <content> — save to project tier
    if args.startswith("save "):
        content = args[5:]
        success = engine.memory.save_tier("project", content)
        return "✅ Saved to project CLAUDE.md" if success else "❌ Save failed"

    if args == "reload":
        content = engine._load_claude_md()
        return f"✅ Reloaded CLAUDE.md ({len(content)} chars)"

    return f"Unknown memory action: {args}"


def _cmd_mode(args: str, ctx: dict) -> str:
    engine = ctx.get("engine")
    if not engine:
        return "No engine available."

    modes = ["ask", "edit", "agent", "plan"]
    if not args:
        current = getattr(engine, 'mode', None)
        current_str = current.value if hasattr(current, 'value') else str(current)
        return f"# Agent Mode\nCurrent: **{current_str}**\nAvailable: {', '.join(modes)}\n\nUse `/mode <mode>` to switch."

    if args.lower() in modes:
        if hasattr(engine, 'set_mode'):
            engine.set_mode(args.lower())
        return f"Switched to **{args.lower()}** mode."
    return f"Unknown mode: {args}. Available: {', '.join(modes)}"


def _cmd_model(args: str, ctx: dict) -> str:
    if not args:
        from config import Config
        current = Config.get_model()
        available = Config.AVAILABLE_MODELS
        lines = [f"# Model\nCurrent: **{current}**\n", "## Available"]
        for m in available:
            lines.append(f"- **{m['id']}**: {m['desc']}")
        return "\n".join(lines)

    from config import Config
    if Config.set_model(args):
        return f"Switched to model: **{args}**"
    return f"Unknown model: {args}"


def _cmd_status(args: str, ctx: dict) -> str:
    engine = ctx.get("engine")
    if not engine:
        return "No engine active."

    lines = ["# Claude Session Status", ""]
    if hasattr(engine, 'messages'):
        lines.append(f"- **Messages**: {len(engine.messages)}")
    if hasattr(engine, '_session_tokens'):
        lines.append(f"- **Tokens used**: {engine._session_tokens:,}")
    if hasattr(engine, '_rounds_used'):
        lines.append(f"- **Rounds**: {engine._rounds_used}")
    if hasattr(engine, 'mode'):
        mode_val = engine.mode.value if hasattr(engine.mode, 'value') else str(engine.mode)
        lines.append(f"- **Mode**: {mode_val}")
    if hasattr(engine, 'tool_bridge'):
        lines.append(f"- **Tools available**: {engine.tool_bridge.get_tool_count()}")
    return "\n".join(lines)


def _cmd_tools(args: str, ctx: dict) -> str:
    engine = ctx.get("engine")
    if not engine or not hasattr(engine, 'tool_bridge'):
        return "Tool system not available."

    defs = engine.tool_bridge.get_tool_definitions()
    lines = [f"# Available Tools ({len(defs)})", ""]
    for d in sorted(defs, key=lambda x: x.get("function", {}).get("name", "")):
        name = d.get("function", {}).get("name", "?")
        desc = d.get("function", {}).get("description", "")[:80]
        lines.append(f"- **`{name}`**: {desc}")
    return "\n".join(lines)


def _cmd_config(args: str, ctx: dict) -> str:
    from config import Config
    mask = lambda s: s[:8] + "..." + s[-4:] if len(s) > 12 else "***"
    return (
        f"# Configuration\n"
        f"Model: {Config.get_model()}\n"
        f"API Key: {mask(Config.DEEPSEEK_API_KEY)}\n"
        f"Base URL: {Config.DEEPSEEK_BASE_URL}\n"
        f"Workspace: {Config.WORKSPACE_ROOT}\n"
        f"Temperature: {Config.TEMPERATURE}\n"
        f"Max Tokens: {Config.MAX_TOKENS}"
    )


def _cmd_hooks(args: str, ctx: dict) -> str:
    engine = ctx.get("engine")
    if not engine or not hasattr(engine, 'hook_system'):
        return "Hook system not available."

    summary = engine.hook_system.get_hooks_summary()
    lines = [f"# Hooks ({summary['total']} total)", ""]
    for event, count in sorted(summary.get("by_event", {}).items()):
        lines.append(f"- **{event}**: {count} hook(s)")
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
# Interjection Parser
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class Interjection:
    """A parsed interjection from model output."""
    type: str  # task_complete, goal_complete, request_approval, etc.
    content: str = ""
    metadata: dict = field(default_factory=dict)


# Patterns for detecting interjections in Claude output
INTERJECTION_PATTERNS = [
    (re.compile(r'\[TASK_COMPLETE\]', re.IGNORECASE), "task_complete"),
    (re.compile(r'\[GOAL_COMPLETE\]', re.IGNORECASE), "goal_complete"),
    (re.compile(r'\[REQUEST_APPROVAL:(.+?)\]', re.IGNORECASE), "request_approval"),
    (re.compile(r'\[PLAN_READY\]', re.IGNORECASE), "plan_ready"),
]


def parse_interjections(text: str) -> list[Interjection]:
    """Parse interjections from model output text."""
    results = []
    for pattern, itype in INTERJECTION_PATTERNS:
        for match in pattern.finditer(text):
            content = match.group(1) if match.groups() else ""
            results.append(Interjection(type=itype, content=content))
    return results


def strip_interjections(text: str) -> str:
    """Remove interjection tags from text."""
    for pattern, _ in INTERJECTION_PATTERNS:
        text = pattern.sub("", text)
    return text.strip()


# ══════════════════════════════════════════════════════════════════════════════
# Factory
# ══════════════════════════════════════════════════════════════════════════════

def create_default_registry() -> ClaudeCommandRegistry:
    """Create a registry with all default Claude commands."""
    reg = ClaudeCommandRegistry()

    reg.register(ClaudeCommand(
        name="help", description="Show all commands",
        handler=_cmd_help, aliases=["help", "h", "?"]))

    reg.register(ClaudeCommand(
        name="clear", description="Clear conversation history",
        handler=_cmd_clear, aliases=["clear"]))

    reg.register(ClaudeCommand(
        name="reset", description="Full reset",
        handler=_cmd_reset, aliases=["reset"]))

    reg.register(ClaudeCommand(
        name="compact", description="Show/manage context compaction",
        handler=_cmd_compact, aliases=["compact"]))

    reg.register(ClaudeCommand(
        name="memory", description="Show/update CLAUDE.md memory",
        handler=_cmd_memory, aliases=["memory", "claude-md"]))

    reg.register(ClaudeCommand(
        name="mode", description="Switch agent mode (ask/edit/agent/plan)",
        handler=_cmd_mode, aliases=["mode"]))

    reg.register(ClaudeCommand(
        name="model", description="Switch or list models",
        handler=_cmd_model, aliases=["model"]))

    reg.register(ClaudeCommand(
        name="status", description="Show session status",
        handler=_cmd_status, aliases=["status"]))

    reg.register(ClaudeCommand(
        name="tools", description="List available tools",
        handler=_cmd_tools, aliases=["tools"]))

    reg.register(ClaudeCommand(
        name="config", description="Show configuration",
        handler=_cmd_config, aliases=["config"]))

    reg.register(ClaudeCommand(
        name="hooks", description="List loaded hooks",
        handler=_cmd_hooks, aliases=["hooks"]))

    return reg
