# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/claude/subagents.py — Sub-agent runtime (Claude Code Task tool port)

Reference surface: claude-code-main/plugins/**/agents/*.md — sub-agent
definitions use YAML frontmatter:

    ---
    name: code-explorer
    description: Deeply analyzes existing codebase features ...
    tools: Glob, Grep, LS, Read, NotebookRead, WebFetch, TodoWrite, ...
    model: sonnet
    color: yellow
    ---
    <system prompt body>

The runtime realizes Claude Code's Task tool semantics:
  • A sub-agent gets an ISOLATED context (fresh system prompt built from
    its definition, the task, and optional parent context) and a tool
    set filtered to its `tools:` frontmatter.
  • SubagentStart / SubagentStop hooks fire around the sub-agent turn;
    SubagentStop hooks can inject feedback (decision/block) like the
    parent's Stop hook.
  • Only the FINAL output returns to the parent, wrapped in the
    "Subagent output" format, so the parent never sees intermediate
    reasoning (matches Claude Code's "The agent's final output will be
    returned to you").
"""

from __future__ import annotations

import json
import logging
import re
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Generator, Optional

from agents.claude.hooks import HookEvent

logger = logging.getLogger("codex.claude.subagents")

FRONTMATTER_RE = re.compile(
    r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.DOTALL)


# ══════════════════════════════════════════════════════════════════════════════
# Definition — agents/*.md frontmatter (claude-code-main plugin format)
# ══════════════════════════════════════════════════════════════════════════════

def _parse_frontmatter(text: str) -> tuple[dict, str]:
    m = FRONTMATTER_RE.match(text.strip())
    if not m:
        return {}, text
    meta: dict = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip().strip('"\'')
    return meta, m.group(2).strip()


@dataclass
class SubagentDefinition:
    """One agents/*.md definition (port of the plugin agent format)."""
    name: str = ""
    description: str = ""
    tools: set = field(default_factory=set)     # frontmatter `tools:` names
    model: str = ""                              # model hint (informational)
    color: str = ""
    system_prompt: str = ""
    source_path: str = ""

    @classmethod
    def from_markdown(cls, text: str, source_path: str = "") -> "SubagentDefinition":
        meta, body = _parse_frontmatter(text)
        tools = set()
        if meta.get("tools"):
            tools = {t.strip() for t in meta["tools"].split(",") if t.strip()}
        return cls(
            name=meta.get("name", ""),
            description=meta.get("description", ""),
            tools=tools,
            model=meta.get("model", ""),
            color=meta.get("color", ""),
            system_prompt=body,
            source_path=source_path,
        )

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "tools": sorted(self.tools),
            "model": self.model,
            "color": self.color,
            "source_path": self.source_path,
        }


@dataclass
class SubagentResult:
    """Output of one sub-agent run."""
    name: str = ""
    output: str = ""
    error: Optional[str] = None
    tools_called: list = field(default_factory=list)
    rounds: int = 0
    tokens: int = 0

    @property
    def ok(self) -> bool:
        return self.error is None

    def to_parent_format(self) -> str:
        """Claude Code 'Subagent output' wrapper for the parent context."""
        header = f"Subagent output ({self.name})"
        if self.error:
            body = f"[ERROR] {self.error}"
        else:
            body = self.output or "[No output]"
        return f"{header}:\n{body}"


class SubagentRegistry:
    """Discovery of agent definitions from .claude/agents/*.md files."""

    def __init__(self):
        self._agents: dict[str, SubagentDefinition] = {}

    def load_dir(self, dir_path: str, source: str = "") -> int:
        """Load every agents/*.md under a directory (project or plugin)."""
        agents_dir = Path(dir_path) / "agents"
        if not agents_dir.is_dir():
            return 0
        loaded = 0
        for md in sorted(agents_dir.glob("*.md")):
            try:
                text = md.read_text(encoding="utf-8", errors="replace")
                definition = SubagentDefinition.from_markdown(
                    text, source_path=str(md))
                if definition.name:
                    self._agents[definition.name] = definition
                    loaded += 1
            except OSError as e:
                logger.warning("failed loading agent %s: %s", md, e)
        return loaded

    def register(self, definition: SubagentDefinition) -> None:
        if definition.name:
            self._agents[definition.name] = definition

    def get(self, name: str) -> Optional[SubagentDefinition]:
        return self._agents.get(name)

    def list_all(self) -> list[SubagentDefinition]:
        return sorted(self._agents.values(), key=lambda d: d.name)

    def __len__(self) -> int:
        return len(self._agents)


# ══════════════════════════════════════════════════════════════════════════════
# Runtime — isolated sub-agent turn
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class SubagentRunConfig:
    """Per-run controls of a sub-agent turn."""
    max_rounds: int = 8
    temperature: float = 0.3
    max_tokens: int = 4_096
    include_parent_context: bool = True


class SubagentRuntime:
    """Runs one sub-agent turn with an isolated context and filtered tools.

    The engine's hook system receives SubagentStart/SubagentStop events;
    a SubagentStop hook may block-and-inject feedback (same protocol as
    the parent Stop hook).
    """

    def __init__(self, parent_engine: Any):
        self._parent = parent_engine
        self._registry = SubagentRegistry()

    # ── discovery ────────────────────────────────────────────────────────

    @property
    def registry(self) -> SubagentRegistry:
        return self._registry

    def load_from_workspace(self, workspace_root: str) -> int:
        count = 0
        # Project-level .claude/agents
        count += self._registry.load_dir(
            str(Path(workspace_root) / ".claude"), source="project")
        # User-level ~/.claude/agents
        count += self._registry.load_dir(
            str(Path.home() / ".claude"), source="user")
        return count

    def list_agents(self) -> list[dict]:
        return [d.to_dict() for d in self._registry.list_all()]

    # ── prompt ───────────────────────────────────────────────────────────

    def build_prompt(self, definition: SubagentDefinition,
                     task: str, parent_context: str = "") -> str:
        """Sub-agent system prompt = definition body + task + context."""
        parts = []
        if definition.system_prompt:
            parts.append(definition.system_prompt)
        if definition.tools:
            parts.append(
                "You have access to these tools: "
                + ", ".join(sorted(definition.tools)))
        parts.append(
            "Work autonomously on the task below. Do not ask the user "
            "questions. Your final output will be returned to the parent "
            "agent — end with a concise result, not a conversational reply.")
        if parent_context:
            parts.append(
                "Relevant parent-agent context:\n" + parent_context)
        return "\n\n".join(parts)

    # ── run ──────────────────────────────────────────────────────────────

    def run(self, name: str, task: str, *,
            config: Optional[SubagentRunConfig] = None,
            parent_context: str = "",
            emit: Optional[Callable[[Any], None]] = None,
            engine_factory: Optional[Callable[[], Any]] = None,
            ) -> SubagentResult:
        """Run one sub-agent turn synchronously (isolated context).

        Args:
            engine_factory: optional zero-arg callable returning the
                sub-engine instance (dependency injection for tests).

        Raises nothing — errors are captured in SubagentResult.error.
        """
        cfg = config or SubagentRunConfig()
        definition = self._registry.get(name)
        if definition is None:
            return SubagentResult(name=name, error=f"unknown agent: {name!r}")

        parent = self._parent
        hooks = getattr(parent, "hook_system", None)
        result = SubagentResult(name=name)

        try:
            # ── SubagentStart hook ─────────────────────────────────────
            if hooks is not None:
                hooks.dispatch(HookEvent.SUBAGENT_START,
                               tool_name=name,
                               context={"agent_name": name, "task": task})

            # ── Build the isolated sub-agent engine ───────────────────
            if engine_factory is not None:
                sub = engine_factory()
            else:
                from agents.claude.engine import ClaudeEngine
                sub = ClaudeEngine(
                    definition=parent.definition,
                    model=parent._model_id,
                    mode=parent.mode,
                    workspace_root=parent._workspace_root,
                )
            sub.messages = []
            system_prompt = self.build_prompt(
                definition, task, parent_context=parent_context)
            sub.messages.append({"role": "system", "content": system_prompt})
            if engine_factory is None or getattr(sub, "_tool_bridge", None) is None:
                # Default path: filter the parent bridge by the
                # sub-agent's declared tools. Factory-built engines
                # keep the bridge they were constructed with.
                sub._tool_bridge = _build_filtered_bridge(
                    parent, definition.tools)

            # ── Sub-agent turn (single task, isolated history) ────────
            text_parts: list[str] = []
            rounds = 0
            for event in sub.chat_stream(task):
                rounds = getattr(sub, "_rounds_used", rounds)
                if event.type == "text":
                    text_parts.append(event.content or "")
                elif event.type == "tool_call":
                    result.tools_called.append(event.tool or "")
                    if emit is not None:
                        emit(event)
                elif event.type == "error":
                    result.error = event.error
            result.output = "".join(text_parts).strip()
            result.rounds = rounds
            result.tokens = sub.total_tokens_used

            # ── SubagentStop hook (block-and-inject feedback) ─────────
            if hooks is not None and not result.error:
                stop_results = hooks.dispatch(
                    HookEvent.SUBAGENT_STOP, tool_name=name,
                    context={"agent_name": name,
                             "agent_output": result.output})
                for stop in stop_results:
                    if getattr(stop, "decision", None) is not None \
                            and stop.decision.value == "deny":
                        result.output = (
                            result.output + "\n\n[Hook feedback] "
                            + (stop.message or ""))
        except Exception as e:  # sub-agent failure must not kill the parent
            logger.exception("sub-agent %s crashed", name)
            result.error = str(e)
        finally:
            if hooks is not None:
                hooks.dispatch(HookEvent.SUBAGENT_END, tool_name=name,
                               context={"agent_name": name})

        return result


def _build_filtered_bridge(parent: Any, allowed_tools: set):
    """Tool bridge restricted to the sub-agent's declared tools."""
    from agents.claude.tool_bridge import create_claude_tool_bridge
    bridge = create_claude_tool_bridge(allowed_tools=allowed_tools or None)
    return bridge
