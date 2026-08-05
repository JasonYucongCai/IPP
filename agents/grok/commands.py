# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/commands.py — Slash Commands + Interjection Parsing (Grok-style)

Ported from Rust: xai-grok-shell session/acp_session_impl/slash_exec.rs
                         + acp_session_impl/interjection.rs

Provides:
  - Slash command handling (/help, /goal, /model, /engine, /reset, etc.)
  - Interjection parsing from model output text
  - Bash extraction from messages (direct execution shortcut)
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional

logger = logging.getLogger("codex.grok.commands")


# ══════════════════════════════════════════════════════════════════════════════
# Slash Command Registry
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class SlashCommand:
    """A registered slash command."""
    name: str
    description: str
    handler: Callable[..., str]
    arg_count: int = 0
    aliases: list[str] = field(default_factory=list)
    hidden: bool = False


class SlashCommandRegistry:
    """Registry of slash commands for the Grok engine.

    Ported from: Grok's slash command execution system.

    Commands:
      /help           — Show all commands
      /goal           — Create/check goal
      /model          — Switch model
      /engine         — Switch engine
      /reset          — Clear conversation
      /files          — List workspace files
      /read <path>    — Read a file
      /run <cmd>      — Run a shell command
      /schedule       — Manage scheduled tasks
      /config         — Show configuration
      /quit           — Exit
      /plan           — Enter plan mode
      /exec           — Execute approved plan
    """

    def __init__(self):
        self._commands: dict[str, SlashCommand] = {}

    def register(self, cmd: SlashCommand) -> None:
        self._commands[cmd.name] = cmd
        for alias in cmd.aliases:
            self._commands[alias] = cmd

    def get(self, name: str) -> Optional[SlashCommand]:
        return self._commands.get(name.lstrip("/").lower())

    def list_visible(self) -> list[SlashCommand]:
        return [c for c in self._commands.values() if not c.hidden]

    def execute(self, input_text: str, context: dict) -> Optional[str]:
        """Parse and execute a slash command. Returns result string or None."""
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
# Default command handlers
# ══════════════════════════════════════════════════════════════════════════════

def _cmd_help(args: str, ctx: dict) -> str:
    registry = ctx.get("registry")
    if registry:
        cmds = registry.list_visible()
        lines = ["# Available Commands", ""]
        for c in cmds:
            lines.append(f"**/{c.name}** — {c.description}")
        return "\n".join(lines)
    return "No commands registered."


def _cmd_goal(args: str, ctx: dict) -> str:
    engine = ctx.get("engine")
    if not engine:
        return "No engine available."
    if not args:
        goals = engine.get_goals_summary()
        active = goals.get("active", 0)
        completed = goals.get("completed", 0)
        total = goals.get("total", 0)
        return f"# Goals\nActive: {active} | Completed: {completed} | Total: {total}\n\nUse `/goal <title>` to create a new goal."
    engine.create_goal(args, "")
    return f"✅ Goal created: **{args}**"


def _cmd_reset(args: str, ctx: dict) -> str:
    engine = ctx.get("engine")
    if engine:
        engine.reset()
    return "Conversation reset. Fresh start!"


def _cmd_model(args: str, ctx: dict) -> str:
    if not args:
        from config import Config
        models = Config.AVAILABLE_MODELS
        lines = ["## Available Models", ""]
        for m in models:
            lines.append(f"- **{m['id']}**: {m['desc']}")
        return "\n".join(lines)
    from config import Config
    if Config.set_model(args):
        return f"Switched to model: **{args}**"
    return f"Unknown model: {args}"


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


def _cmd_files(args: str, ctx: dict) -> str:
    import os
    ws = ctx.get("workspace_root", ".")
    lines = ["# Workspace Files", ""]
    count = 0
    for root, dirs, files in os.walk(ws):
        depth = root.replace(ws, "").count(os.sep)
        if depth > 2:
            dirs.clear()
            continue
        for f in files[:5]:
            lines.append(f"- {os.path.relpath(os.path.join(root, f), ws)}")
            count += 1
            if count >= 30:
                lines.append("... (truncated)")
                return "\n".join(lines)
    return "\n".join(lines) if count > 0 else "No files found."


# ══════════════════════════════════════════════════════════════════════════════
# Built-in command registry factory
# ══════════════════════════════════════════════════════════════════════════════

def create_default_registry() -> SlashCommandRegistry:
    """Create a SlashCommandRegistry with all default Grok commands."""
    reg = SlashCommandRegistry()
    reg.register(SlashCommand("help", "Show available commands", _cmd_help, aliases=["h", "?"]))
    reg.register(SlashCommand("goal", "Create or check goals", _cmd_goal, aliases=["goals"]))
    reg.register(SlashCommand("reset", "Clear conversation history", _cmd_reset, aliases=["clear"]))
    reg.register(SlashCommand("model", "Switch AI model", _cmd_model, aliases=["models"]))
    reg.register(SlashCommand("config", "Show configuration", _cmd_config, aliases=["cfg"]))
    reg.register(SlashCommand("files", "List workspace files", _cmd_files, aliases=["ls"]))
    reg.register(SlashCommand("plan", "Enter plan mode", lambda a, c: "Use enter_plan_mode tool for structured planning.", aliases=["planner"]))
    return reg


# ══════════════════════════════════════════════════════════════════════════════
# Interjection Parser
# ══════════════════════════════════════════════════════════════════════════════

INTERJECTION_PATTERNS = [
    # Task complete markers
    (r"\[TASK_COMPLETE\]", "task_complete"),
    (r"TASK_COMPLETE", "task_complete"),
    # Plan mode markers
    (r"\[PLAN_MODE\]", "plan_mode"),
    (r"\[EXECUTE_PLAN\]", "execute_plan"),
    # Goal markers
    (r"\[GOAL:\s*(.+?)\]", "goal_set"),
    (r"\[GOAL_COMPLETE\]", "goal_complete"),
    # Question markers
    (r"\[QUESTION:\s*(.+?)\]", "question"),
    # Bash extraction
    (r"```bash\n(.+?)\n```", "bash_block"),
]


@dataclass
class Interjection:
    """A parsed interjection from model output."""
    type: str                       # task_complete, plan_mode, goal_set, etc.
    content: str = ""               # Extracted content
    original_text: str = ""         # Full original text (with interjection removed = clean text)


def parse_interjections(text: str) -> list[Interjection]:
    """Parse interjections from model output text.

    Returns list of Interjections found. The caller should remove
    matched patterns from the text before displaying to the user.
    """
    results = []
    for pattern, itype in INTERJECTION_PATTERNS:
        match = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
        if match:
            content = match.group(1) if match.lastindex else ""
            results.append(Interjection(
                type=itype, content=content, original_text=match.group(0)))
    return results


def strip_interjections(text: str) -> str:
    """Remove all interjection patterns from text."""
    for pattern, _ in INTERJECTION_PATTERNS:
        text = re.sub(pattern, "", text, flags=re.IGNORECASE | re.DOTALL)
    return text.strip()


# ══════════════════════════════════════════════════════════════════════════════
# Bash Extraction
# ══════════════════════════════════════════════════════════════════════════════

def extract_bash_blocks(text: str) -> list[str]:
    """Extract bash code blocks from text for direct execution."""
    pattern = r"```(?:bash|sh|shell)\s*\n(.*?)```"
    matches = re.findall(pattern, text, re.DOTALL)
    return [m.strip() for m in matches]


def has_executable_bash(text: str) -> bool:
    """Check if text contains an executable bash block."""
    return bool(extract_bash_blocks(text))
