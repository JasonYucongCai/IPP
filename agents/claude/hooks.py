# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/claude/hooks.py — Claude Code Hook System

Ported from: Anthropic Claude Code CLI hook system (TypeScript → Python)

Claude Code's hook system with 15 event types:
  - SessionStart, SessionEnd, Stop, StopFailure
  - PreToolUse (blocking), PostToolUse, PostToolUseFailure
  - PermissionDenied, UserPromptSubmit, Notification
  - SubagentStart, SubagentStop, SubagentEnd
  - PreCompact, PostCompact

Key features:
  - File-based discovery (.claude/hooks/)
  - Regex + exact-match matchers
  - Command + HTTP handler types
  - PreToolUse blocking with fail-open semantics
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger("codex.claude.hooks")


# ══════════════════════════════════════════════════════════════════════════════
# Hook Event Types — Claude Code 15 event types
# ══════════════════════════════════════════════════════════════════════════════

class HookEvent(str, Enum):
    """All 15 Claude Code hook event types."""
    SESSION_START = "SessionStart"
    SESSION_END = "SessionEnd"
    STOP = "Stop"
    STOP_FAILURE = "StopFailure"
    PRE_TOOL_USE = "PreToolUse"
    POST_TOOL_USE = "PostToolUse"
    POST_TOOL_USE_FAILURE = "PostToolUseFailure"
    PERMISSION_DENIED = "PermissionDenied"
    USER_PROMPT_SUBMIT = "UserPromptSubmit"
    NOTIFICATION = "Notification"
    SUBAGENT_START = "SubagentStart"
    SUBAGENT_STOP = "SubagentStop"
    SUBAGENT_END = "SubagentEnd"
    PRE_COMPACT = "PreCompact"
    POST_COMPACT = "PostCompact"

    @property
    def is_blocking(self) -> bool:
        """Only PreToolUse can block/deny execution."""
        return self == HookEvent.PRE_TOOL_USE

    @property
    def is_lifecycle(self) -> bool:
        """Lifecycle events fire at session/turn boundaries."""
        return self in (HookEvent.SESSION_START, HookEvent.SESSION_END)

    @classmethod
    def canonical(cls, name: str) -> Optional["HookEvent"]:
        """Get canonical event from any reasonable string."""
        normalized = name.lower().replace(" ", "").replace("_", "").replace("-", "")
        for event in cls:
            if event.value.lower().replace("_", "") == normalized:
                return event
        return None


# ══════════════════════════════════════════════════════════════════════════════
# Hook Matcher
# ══════════════════════════════════════════════════════════════════════════════

class MatcherKind(Enum):
    ALL = "all"
    EXACT = "exact"
    REGEX = "regex"


# ══════════════════════════════════════════════════════════════════════════
# IfMatcher — the advanced `if:` syntax (Claude Code hooks.json)
# ══════════════════════════════════════════════════════════════════════════

class IfMatcher:
    """Advanced per-hook matcher: `Bash(git commit:*)` / `Edit|Write`.

    Real format (claude-code-main hooks.json):
        "if": "Bash(git commit:*)"
    Syntax: ToolName(pattern) — pattern is a shell glob over the tool's
    primary input string (e.g. the Bash command).
    """

    def __init__(self, tool: str, pattern: str):
        self.tool = tool.strip().lower()
        self.pattern = pattern.strip()

    @classmethod
    def parse(cls, expr: str) -> Optional["IfMatcher"]:
        expr = (expr or "").strip()
        if not expr or expr == "*":
            return None
        if "(" in expr and expr.endswith(")"):
            tool, _, pattern = expr.partition("(")
            return cls(tool, pattern[:-1])
        return None

    def matches(self, tool_name: str, tool_input: dict) -> bool:
        name = (tool_name or "").strip().lower()
        # Tool aliases (Bash → shell_command etc.)
        aliases = HookMatcher.CLAUDE_ALIASES
        expanded = {name}
        for alias, target in aliases.items():
            if name == alias:
                expanded.add(target)
            if name == target:
                expanded.add(alias)
        if self.tool not in expanded:
            return False
        if self.pattern == "*":
            return True
        primary = _primary_arg(tool_input)
        import fnmatch
        # Real Claude `if` semantics: `Bash(git commit:*)` requires the
        # text before ':' as a literal prefix, then globs the remainder.
        if ":" in self.pattern:
            prefix, _, suffix = self.pattern.partition(":")
            if not primary.startswith(prefix):
                return False
            return fnmatch.fnmatch(primary[len(prefix):], suffix or "*")
        return fnmatch.fnmatch(primary, self.pattern)


def _primary_arg(tool_input: dict) -> str:
    """The tool's primary string argument (Claude matching convention)."""
    if not isinstance(tool_input, dict):
        return ""
    for key in ("command", "path", "file_path", "pattern", "query",
                "directory", "name", "url", "task", "question"):
        if key in tool_input:
            return str(tool_input[key])
    return ""


@dataclass
class HookMatcher:
    """Matches hook events to specific tools/conditions."""
    kind: MatcherKind = MatcherKind.ALL
    names: list[str] = field(default_factory=list)
    pattern: Optional[re.Pattern] = None

    # Claude → Grok/Codex tool name aliases
    CLAUDE_ALIASES = {
        "bash": "shell_command",
        "run_terminal_command": "shell_command",
        "read": "read_file",
        "write": "write_file",
        "edit": "replace_string",
        "grep": "grep_search",
        "glob": "search_files",
        "ls": "list_directory",
        "web_search": "web_search",
        "web_fetch": "fetch_webpage",
        "task": "spawn_agent",
        "todo_write": "manage_todo_list",
        "kill_task": "cancel_agent",
        "ask": "ask_user_question",
        "notebook_edit": "edit_notebook",
    }

    def is_match(self, tool_name: str) -> bool:
        if self.kind == MatcherKind.ALL:
            return True
        if self.kind == MatcherKind.EXACT:
            expanded = set()
            for n in self.names:
                expanded.add(n)
                lower = n.lower()
                expanded.add(lower)
                if n in self.CLAUDE_ALIASES:
                    expanded.add(self.CLAUDE_ALIASES[n])
                if lower in self.CLAUDE_ALIASES:
                    expanded.add(self.CLAUDE_ALIASES[lower])
            return tool_name in expanded or tool_name.lower() in expanded
        if self.kind == MatcherKind.REGEX and self.pattern:
            return bool(self.pattern.search(tool_name))
        return False

    @classmethod
    def from_config(cls, matchers: list) -> "HookMatcher":
        """Parse matchers from config.

        Supports the real hooks.json group syntax
        ("matcher": "Edit|Write|MultiEdit|NotebookEdit"), single names,
        /regex/ strings, and dicts.
        """
        if isinstance(matchers, str):
            matchers = [matchers]
        if not matchers:
            return cls(kind=MatcherKind.ALL)

        if any(m == "*" or m == "" or (isinstance(m, dict) and m.get("kind") == "all")
               for m in matchers):
            return cls(kind=MatcherKind.ALL)

        regex_patterns = []
        exact_names = []
        for m in matchers:
            if isinstance(m, dict):
                if m.get("kind") == "regex":
                    regex_patterns.append(m.get("pattern", ""))
                elif m.get("kind") == "exact":
                    exact_names.append(m.get("name", ""))
            elif isinstance(m, str):
                if m.startswith("/") and m.endswith("/"):
                    regex_patterns.append(m[1:-1])
                else:
                    # Real format: pipe-separated tool names in one string
                    exact_names.extend(
                        n.strip() for n in m.split("|") if n.strip())

        if regex_patterns:
            combined = "|".join(f"({p})" for p in regex_patterns)
            return cls(kind=MatcherKind.REGEX, pattern=re.compile(combined))
        if exact_names:
            return cls(kind=MatcherKind.EXACT, names=exact_names)
        return cls(kind=MatcherKind.ALL)


# ══════════════════════════════════════════════════════════════════════════════
# Hook Spec & Result
# ══════════════════════════════════════════════════════════════════════════════

class HookDecision(Enum):
    ALLOW = "allow"
    DENY = "deny"
    CONTINUE = "continue"  # No decision, continue checking


@dataclass
class HookResult:
    """Result of a hook execution."""
    decision: HookDecision = HookDecision.CONTINUE
    message: str = ""
    output: str = ""
    error: Optional[str] = None
    # Stop-hook advanced protocol (claude-code-main):
    # {"decision": "block", "reason": "<prompt fed back>",
    #  "systemMessage": "..."}
    block_reason: str = ""
    system_message: str = ""


@dataclass
class HookSpec:
    """A single hook specification."""
    event: HookEvent
    matcher: HookMatcher
    command: str = ""
    timeout_secs: int = 30
    env: dict[str, str] = field(default_factory=dict)
    disabled: bool = False
    source_path: str = ""
    # Advanced protocol (claude-code-main hooks.json):
    if_matcher: Optional[IfMatcher] = None   # per-hook `if:` matcher
    async_rewake: bool = False               # run async, rewake on output
    rewake_message: str = ""
    rewake_summary: str = ""

    @classmethod
    def from_dict(cls, d: dict) -> "HookSpec":
        event = HookEvent.canonical(d.get("event", "")) or HookEvent.PRE_TOOL_USE
        return cls(
            event=event,
            matcher=HookMatcher.from_config(d.get("matcher", d.get("matchers", []))),
            command=d.get("command", ""),
            timeout_secs=d.get("timeout", 30),
            env=d.get("env", {}),
            disabled=d.get("disabled", False),
            source_path=d.get("source_path", ""),
            if_matcher=IfMatcher.parse(d.get("if", "")),
            async_rewake=bool(d.get("asyncRewake", False)),
            rewake_message=d.get("rewakeMessage", ""),
            rewake_summary=d.get("rewakeSummary", ""),
        )


# ══════════════════════════════════════════════════════════════════════════════
# Hook Runner
# ══════════════════════════════════════════════════════════════════════════════

class ClaudeHookRunner:
    """Runs hook commands and collects results."""

    def run_hook(self, spec: HookSpec, context: dict) -> HookResult:
        """Execute a hook command.

        Args:
            spec: The hook specification.
            context: Context data to pass to the hook (as env vars + stdin).

        Returns:
            HookResult with decision, output, and any error.
        """
        if spec.disabled or not spec.command:
            return HookResult(decision=HookDecision.CONTINUE)

        try:
            env = os.environ.copy()
            env.update(spec.env)

            # Pass context as environment variables
            for key, value in context.items():
                if isinstance(value, (str, int, float, bool)):
                    env[f"CLAUDE_HOOK_{key.upper()}"] = str(value)

            proc = subprocess.run(
                spec.command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=spec.timeout_secs,
                env=env,
                input=json.dumps(context) if context else None,
            )

            output = proc.stdout.strip()
            stderr = proc.stderr.strip()

            # Parse JSON decision from stdout if present
            decision = HookDecision.CONTINUE
            block_reason = ""
            system_message = ""
            if output:
                try:
                    data = json.loads(output)
                    if "decision" in data:
                        decision_str = data["decision"].lower()
                        if decision_str == "block" or decision_str == "deny":
                            decision = HookDecision.DENY
                            # Stop-hook block carries the continuation
                            # prompt (ralph-wiggum protocol)
                            block_reason = data.get("reason", "")
                        elif decision_str == "allow":
                            decision = HookDecision.ALLOW
                    system_message = data.get("systemMessage", "")
                except json.JSONDecodeError:
                    pass

            return HookResult(
                decision=decision,
                message=output or "",
                output=output,
                error=stderr if stderr else None,
                block_reason=block_reason,
                system_message=system_message,
            )

        except subprocess.TimeoutExpired:
            logger.warning(f"Hook timed out after {spec.timeout_secs}s: {spec.command}")
            return HookResult(
                decision=HookDecision.CONTINUE,
                error=f"Timeout after {spec.timeout_secs}s",
            )
        except Exception as e:
            logger.error(f"Hook execution failed: {e}")
            return HookResult(
                decision=HookDecision.CONTINUE,
                error=str(e),
            )


# ══════════════════════════════════════════════════════════════════════════════
# Hook Registry
# ══════════════════════════════════════════════════════════════════════════════

class ClaudeHookRegistry:
    """Stores all loaded hooks, grouped by event."""

    def __init__(self):
        self._by_event: dict[HookEvent, list[HookSpec]] = {}

    def register(self, spec: HookSpec) -> None:
        """Register a hook spec."""
        self._by_event.setdefault(spec.event, []).append(spec)

    def hooks_for(self, event: HookEvent, tool_name: str = "") -> list[HookSpec]:
        """Get hooks matching an event and optional tool name."""
        specs = self._by_event.get(event, [])
        if tool_name:
            return [s for s in specs if s.matcher.is_match(tool_name)]
        return [s for s in specs if not s.disabled]

    def count(self) -> int:
        """Total number of registered hooks."""
        return sum(len(specs) for specs in self._by_event.values())

    def list_all(self) -> list[HookSpec]:
        """List all hooks."""
        all_hooks = []
        for specs in self._by_event.values():
            all_hooks.extend(specs)
        return all_hooks

    def clear(self) -> None:
        """Clear all hooks."""
        self._by_event.clear()


# ══════════════════════════════════════════════════════════════════════════════
# Hook System (Main Facade)
# ══════════════════════════════════════════════════════════════════════════════

class ClaudeHookSystem:
    """Main hook system for Claude Code engine.

    Discovers hooks from:
      - ~/.claude/hooks/ (user-level)
      - .claude/hooks/ (project-level)

    Usage:
        hooks = ClaudeHookSystem(workspace_root)
        hooks.load()
        decision = hooks.dispatch_pre_tool("shell_command", {"command": "ls"})
    """

    def __init__(self, workspace_root: str = ""):
        self._workspace_root = workspace_root
        self.registry = ClaudeHookRegistry()
        self.runner = ClaudeHookRunner()
        self._loaded = False
        import queue
        self._rewake_queue: "queue.Queue" = queue.Queue()

    @property
    def user_hooks_dir(self) -> str:
        return os.path.join(os.path.expanduser("~"), ".claude", "hooks")

    @property
    def project_hooks_dir(self) -> str:
        if not self._workspace_root:
            return ""
        return os.path.join(self._workspace_root, ".claude", "hooks")

    # ── Discovery ────────────────────────────────────────────────────

    def load(self) -> int:
        """Load hooks from all discovery paths."""
        self.registry.clear()

        # Load from project hooks
        if self.project_hooks_dir:
            self._load_from_dir(self.project_hooks_dir, "project")

        # Load from user hooks
        self._load_from_dir(self.user_hooks_dir, "user")

        self._loaded = True
        count = self.registry.count()
        logger.info(f"Loaded {count} Claude hooks")
        return count

    def _load_from_dir(self, dir_path: str, source: str) -> None:
        """Load all hook files from a directory."""
        if not os.path.isdir(dir_path):
            return
        try:
            for entry in sorted(os.listdir(dir_path)):
                if entry.startswith("."):
                    continue
                full_path = os.path.join(dir_path, entry)
                if os.path.isfile(full_path):
                    self._load_file(full_path, source)
        except OSError as e:
            logger.warning(f"Error scanning hooks dir {dir_path}: {e}")

    def _load_file(self, file_path: str, source: str) -> None:
        """Load hooks from a single file."""
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                content = f.read()

            # Try JSON
            try:
                data = json.loads(content)
                self._load_hooks_json(data, file_path)
                return
            except json.JSONDecodeError:
                pass

            # Treat each non-empty line as a command
            for line in content.splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    spec = HookSpec(
                        event=HookEvent.PRE_TOOL_USE,
                        matcher=HookMatcher(kind=MatcherKind.ALL),
                        command=line,
                        source_path=file_path,
                    )
                    self.registry.register(spec)

        except Exception as e:
            logger.warning(f"Error loading hook file {file_path}: {e}")

    def _load_hooks_json(self, data: dict, file_path: str) -> None:
        """Parse the REAL Claude Code hooks.json format:

        {"hooks": {"EventName": [{"hooks": [{type, command, timeout,
         if, asyncRewake, ...}], "matcher": "Edit|Write|..."}]}}

        (claude-code-main/plugins/**/hooks/hooks.json). Legacy list
        format [{event, command, ...}] is also accepted.
        """
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict):
                    spec = HookSpec.from_dict(item)
                    spec.source_path = file_path
                    self.registry.register(spec)
            return
        hooks_section = data.get("hooks", data)
        if not isinstance(hooks_section, dict):
            return
        for event_name, groups in hooks_section.items():
            event = HookEvent.canonical(event_name)
            if event is None or not isinstance(groups, list):
                continue
            for group in groups:
                if not isinstance(group, dict):
                    continue
                matcher_conf = group.get("matcher",
                                         group.get("matchers", []))
                for hook_conf in group.get("hooks", []):
                    if not isinstance(hook_conf, dict):
                        continue
                    spec = HookSpec.from_dict({
                        "event": event.value,
                        "matcher": matcher_conf,
                        "command": hook_conf.get("command", ""),
                        "timeout": hook_conf.get("timeout", 30),
                        "env": hook_conf.get("env", {}),
                        "if": hook_conf.get("if", ""),
                        "asyncRewake": hook_conf.get("asyncRewake", False),
                        "rewakeMessage": hook_conf.get("rewakeMessage", ""),
                        "rewakeSummary": hook_conf.get("rewakeSummary", ""),
                    })
                    spec.source_path = file_path
                    self.registry.register(spec)

    # ── Dispatch ──────────────────────────────────────────────────────

    def dispatch(self, event: HookEvent, tool_name: str = "",
                 context: dict = None) -> list[HookResult]:
        """Dispatch an event to matching hooks.

        Returns list of results from all matching hooks.
        For non-blocking events, all hooks run regardless of decisions.
        Hooks with an `if:` matcher additionally require the tool input
        (context["tool_input"]) to match the advanced pattern.
        """
        if not self._loaded:
            self.load()

        ctx = context or {}
        specs = self.registry.hooks_for(event, tool_name)
        results = []

        for spec in specs:
            if spec.disabled:
                continue
            # Advanced `if:` matcher — per-hook tool-input condition
            if spec.if_matcher is not None and not spec.if_matcher.matches(
                    tool_name, ctx.get("tool_input", {})):
                continue
            # asyncRewake: fire in background, rewake handled by engine
            if spec.async_rewake:
                self._dispatch_async(spec, ctx)
                continue
            result = self.runner.run_hook(spec, ctx)
            results.append(result)

            # For blocking events, stop on first DENY
            if event.is_blocking and result.decision == HookDecision.DENY:
                break

        return results

    def _dispatch_async(self, spec: HookSpec, context: dict) -> None:
        """Run a rewake hook on a background thread; push its output to
        the engine's rewake queue when it finishes (asyncRewake)."""
        import threading

        def worker():
            result = self.runner.run_hook(spec, context)
            if not result.output or not result.output.strip():
                return
            rewake = {
                "summary": spec.rewake_summary or "Background hook finished",
                "message": (spec.rewake_message
                            or "Background hook output:"),
                "output": result.output,
            }
            # Only Session-endowed objects with a rewake queue are fed
            queue = getattr(self, "_rewake_queue", None)
            if queue is not None:
                queue.put(rewake)
            logger.debug("asyncRewake hook produced output for %s",
                         spec.event.value)

        t = threading.Thread(target=worker, daemon=True,
                             name=f"claude-hook-{spec.event.value}")
        t.start()

    def drain_rewakes(self) -> list:
        """Engine-facing: pop any finished asyncRewake outputs."""
        queue = getattr(self, "_rewake_queue", None)
        if queue is None:
            return []
        items = []
        while True:
            try:
                items.append(queue.get_nowait())
            except Exception:
                break
        return items

    def dispatch_pre_tool(self, tool_name: str, args: dict = None) -> HookDecision:
        """Dispatch PreToolUse event. Returns DENY if any hook blocks."""
        results = self.dispatch(
            HookEvent.PRE_TOOL_USE,
            tool_name=tool_name,
            context={"tool_name": tool_name, "tool_input": args or {}},
        )
        for result in results:
            if result.decision == HookDecision.DENY:
                logger.info(f"PreToolUse hook blocked '{tool_name}': {result.message}")
                return HookDecision.DENY
        return HookDecision.ALLOW

    def dispatch_post_tool(self, tool_name: str, args: dict = None,
                           result: str = "") -> None:
        """Dispatch PostToolUse event."""
        self.dispatch(
            HookEvent.POST_TOOL_USE,
            tool_name=tool_name,
            context={
                "tool_name": tool_name,
                "tool_input": args or {},
                "tool_output": result,
            },
        )

    def dispatch_stop(self, *, transcript_path: str = "",
                      stop_cause: str = "turn_end",
                      tool_name: str = "",
                      context: dict = None) -> list[HookResult]:
        """Dispatch the Stop event with the advanced hook context.

        The context mirrors the real Stop hook input: transcript_path,
        stop_cause, session data. Results carry block_reason for the
        block-and-continue protocol (ralph-wiggum pattern).
        """
        ctx = dict(context or {})
        ctx["transcript_path"] = transcript_path
        ctx["stop_cause"] = stop_cause
        return self.dispatch(HookEvent.STOP, tool_name=tool_name,
                             context=ctx)

    # ── Query ─────────────────────────────────────────────────────────

    def get_hooks_summary(self) -> dict:
        """Get summary of all loaded hooks."""
        by_event = {}
        for event in HookEvent:
            specs = self.registry.hooks_for(event)
            if specs:
                by_event[event.value] = len(specs)
        return {
            "total": self.registry.count(),
            "by_event": by_event,
        }
