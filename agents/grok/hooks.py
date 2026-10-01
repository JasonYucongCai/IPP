# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/hooks.py — Grok Hook System (15 event types, file discovery, matchers)

Ported from Rust: xai-grok-hooks (event.rs, matcher.rs, config.rs, discovery.rs, dispatcher.rs)

Complete Grok-style hook system with:
  - 15 event types (SessionStart, Stop, PreToolUse, PostToolUse, etc.)
  - File-based discovery (~/.grok/hooks/ and .grok/hooks/)
  - Regex + exact-match matchers with external→Grok alias expansion
  - PreToolUse blocking with fail-open semantics
  - Command + HTTP handler types
  - Per-hook trust/disable toggles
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

logger = logging.getLogger("codex.grok.hooks")


# ══════════════════════════════════════════════════════════════════════════════
# Hook Event Types — ported from Rust HookEventName (15 variants)
# ══════════════════════════════════════════════════════════════════════════════

class HookEvent(str, Enum):
    """All 15 hook event types from Grok. Only PreToolUse can block execution."""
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
        """Get canonical event from any reasonable string representation."""
        name_lower = name.lower().replace(" ", "").replace("_", "").replace("-", "")
        for event in cls:
            if event.value.lower().replace("_", "") == name_lower:
                return event
        return None


# ══════════════════════════════════════════════════════════════════════════════
# Hook Matcher — ported from Rust HookMatcher
# ══════════════════════════════════════════════════════════════════════════════

class MatcherKind(Enum):
    ALL = "all"       # Match everything
    EXACT = "exact"   # Exact name match
    REGEX = "regex"   # Regex pattern match


@dataclass
class HookMatcher:
    """Matches hook events to specific tools/conditions.

    Supports Claude→Grok tool name alias expansion:
      - "Bash" → "run_terminal_command"
      - "Read" → "read_file"
      etc.
    """
    kind: MatcherKind = MatcherKind.ALL
    names: list[str] = field(default_factory=list)
    pattern: Optional[re.Pattern] = None

    # Claude→Grok tool name aliases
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
    }

    def is_match(self, tool_name: str) -> bool:
        if self.kind == MatcherKind.ALL:
            return True
        if self.kind == MatcherKind.EXACT:
            expanded_names = set()
            for n in self.names:
                expanded_names.add(n)
                if n in self.CLAUDE_ALIASES:
                    expanded_names.add(self.CLAUDE_ALIASES[n])
            return tool_name in expanded_names
        if self.kind == MatcherKind.REGEX and self.pattern:
            return bool(self.pattern.search(tool_name))
        return False

    @classmethod
    def from_config(cls, matchers: list[str | dict]) -> "HookMatcher":
        """Parse matchers from hook config."""
        if not matchers:
            return cls(kind=MatcherKind.ALL)

        # If any entry is "*" or empty, match all
        if any(m == "*" or m == "" or (isinstance(m, dict) and m.get("kind") == "all")
               for m in matchers):
            return cls(kind=MatcherKind.ALL)

        # Check for regex patterns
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
                    exact_names.append(m)

        if regex_patterns:
            combined = "|".join(f"({p})" for p in regex_patterns)
            return cls(kind=MatcherKind.REGEX, pattern=re.compile(combined))
        if exact_names:
            return cls(kind=MatcherKind.EXACT, names=exact_names)
        return cls(kind=MatcherKind.ALL)


# ══════════════════════════════════════════════════════════════════════════════
# Hook Config & Spec — ported from Rust (config.rs)
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class HookSpec:
    """A single hook specification parsed from config."""
    event: HookEvent
    matcher: HookMatcher
    command: str = ""               # Shell command to run
    http_url: str = ""              # HTTP endpoint to POST
    timeout_secs: int = 30
    env: dict[str, str] = field(default_factory=dict)
    disabled: bool = False

    @classmethod
    def from_dict(cls, d: dict) -> "HookSpec":
        event = HookEvent.canonical(d.get("event", "")) or HookEvent.PRE_TOOL_USE
        return cls(
            event=event,
            matcher=HookMatcher.from_config(d.get("matcher", d.get("matchers", []))),
            command=d.get("command", ""),
            http_url=d.get("http_url", d.get("http", "")),
            timeout_secs=d.get("timeout", 30),
            env=d.get("env", {}),
            disabled=d.get("disabled", False),
        )


@dataclass
class HooksMap:
    """All hooks loaded for a session, grouped by event."""
    by_event: dict[HookEvent, list[HookSpec]] = field(default_factory=dict)

    def hooks_for(self, event: HookEvent, tool_name: str = "") -> list[HookSpec]:
        """Get all hooks matching an event and optional tool name."""
        specs = self.by_event.get(event, [])
        if tool_name:
            return [s for s in specs if s.matcher.is_match(tool_name)]
        return specs

    def is_empty(self) -> bool:
        return all(len(v) == 0 for v in self.by_event.values())

    def all_hooks(self) -> list[HookSpec]:
        result = []
        for specs in self.by_event.values():
            result.extend(specs)
        return result


# ══════════════════════════════════════════════════════════════════════════════
# Hook Discovery — ported from Rust discovery.rs
# ══════════════════════════════════════════════════════════════════════════════

class HookRegistry:
    """Discovers and manages hooks from filesystem directories.

    Ported from: xai-grok-hooks discovery.rs

    Discovery order:
      1. ~/.grok/hooks/ (user-level)
      2. .grok/hooks/ (project-level)

    Each .json file can contain a single hook or an array of hooks.
    """

    def __init__(self, workspace_root: str = ""):
        self._workspace_root = Path(workspace_root) if workspace_root else None
        self._hooks_map = HooksMap()
        self._loaded = False

    def load(self) -> HooksMap:
        """Discover and load all hooks. Returns the hooks map."""
        if self._loaded:
            return self._hooks_map

        self._hooks_map = HooksMap()

        # Search directories
        search_dirs = []
        user_dir = Path.home() / ".grok" / "hooks"
        if user_dir.exists():
            search_dirs.append(user_dir)
        if self._workspace_root:
            proj_dir = self._workspace_root / ".grok" / "hooks"
            if proj_dir.exists():
                search_dirs.append(proj_dir)

        for search_dir in search_dirs:
            self._load_from_dir(search_dir)

        self._loaded = True
        logger.debug(f"Loaded {len(self._hooks_map.all_hooks())} hooks from {len(search_dirs)} dirs")
        return self._hooks_map

    def _load_from_dir(self, directory: Path) -> None:
        """Load all .json hook files from a directory."""
        if not directory.exists():
            return
        for json_file in sorted(directory.glob("*.json")):
            try:
                content = json_file.read_text(encoding="utf-8")
                data = json.loads(content)

                # Support single hook or array of hooks
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if isinstance(item, dict) and "event" in item:
                        spec = HookSpec.from_dict(item)
                        if not spec.disabled:
                            self._hooks_map.by_event.setdefault(
                                spec.event, []).append(spec)
            except Exception as e:
                logger.warning(f"Failed to load hook {json_file}: {e}")

    @property
    def hooks(self) -> HooksMap:
        return self._hooks_map

    def hooks_for(self, event: HookEvent, tool_name: str = "") -> list[HookSpec]:
        return self.hooks.hooks_for(event, tool_name)

    def is_empty(self) -> bool:
        return self.hooks.is_empty()

    def reload(self) -> HooksMap:
        self._loaded = False
        return self.load()


# ══════════════════════════════════════════════════════════════════════════════
# Hook Runner — executes hook commands/HTTP requests
# ══════════════════════════════════════════════════════════════════════════════

class HookDecision(Enum):
    ALLOW = "allow"
    DENY = "deny"
    ASK = "ask"          # PreToolUse: escalate to permission prompt
    DEFER = "defer"       # PreToolUse: ask the model to wait/retry later


@dataclass
class HookResult:
    """Result of running a hook."""
    decision: HookDecision = HookDecision.ALLOW
    stdout: str = ""
    stderr: str = ""
    exit_code: int = 0
    error: Optional[str] = None
    modified_env: dict[str, str] = field(default_factory=dict)
    injected_context: str = ""
    # Stop-gate protocol (Rust StopHookOutcome):
    block_reason: str = ""
    additional_context: str = ""
    force_stop: bool = False
    system_message: str = ""


def _parse_hook_stdout(stdout: str) -> dict:
    """Parse the JSON decision protocol from hook stdout:

      {decision: allow|ask|deny|defer|block, reason, hookSpecificOutput:
       {additionalContext, systemMessage, permissionDecision}}

    Exit 2 = block regardless of JSON (Rust exit-2 semantics).
    """
    if not stdout or not stdout.strip():
        return {}
    try:
        data = json.loads(stdout)
        if not isinstance(data, dict):
            return {}
        return data
    except json.JSONDecodeError:
        return {}


class HookRunner:
    """Runs hook commands/HTTP requests with timeout and env expansion.

    Ported from: xai-grok-hooks runner/
    """

    def run(self, spec: HookSpec, payload: dict) -> HookResult:
        """Execute a hook. Returns the result.

        Fail-open: if the hook fails, we allow the operation to proceed.
        """
        if spec.command:
            return self._run_command(spec, payload)
        elif spec.http_url:
            return self._run_http(spec, payload)
        return HookResult(decision=HookDecision.ALLOW)

    def _run_command(self, spec: HookSpec, payload: dict) -> HookResult:
        """Run a shell command hook.

        Rust grok protocol: the hook payload is delivered as JSON on
        STDIN; the hook replies with JSON on stdout.
        """
        env = os.environ.copy()
        env.update(spec.env)
        env["GROK_HOOK_PAYLOAD"] = json.dumps(payload)

        try:
            proc = subprocess.run(
                spec.command, shell=True, capture_output=True, text=True,
                timeout=spec.timeout_secs, env=env,
                input=json.dumps(payload),
            )
            parsed = _parse_hook_stdout(proc.stdout)
            decision_str = str(parsed.get("decision", "allow")).lower()
            # Rust: exit 2 = block regardless of JSON
            if proc.returncode == 2:
                decision = HookDecision.DENY
            else:
                decision = {
                    "allow": HookDecision.ALLOW,
                    "deny": HookDecision.DENY,
                    "block": HookDecision.DENY,
                    "ask": HookDecision.ASK,
                    "defer": HookDecision.DEFER,
                }.get(decision_str, HookDecision.ALLOW)
            hook_output = parsed.get("hookSpecificOutput", {}) \
                if isinstance(parsed.get("hookSpecificOutput"), dict) else {}
            return HookResult(
                decision=decision,
                stdout=proc.stdout,
                stderr=proc.stderr,
                exit_code=proc.returncode,
                injected_context=hook_output.get("additionalContext", ""),
                block_reason=str(parsed.get("reason", ""))
                if decision == HookDecision.DENY else "",
                additional_context=hook_output.get("additionalContext", ""),
                system_message=hook_output.get("systemMessage", "")
                or str(parsed.get("systemMessage", "")),
            )
        except subprocess.TimeoutExpired:
            return HookResult(decision=HookDecision.ALLOW,
                              error=f"Hook timed out after {spec.timeout_secs}s")
        except Exception as e:
            return HookResult(decision=HookDecision.ALLOW, error=str(e))

    def _run_http(self, spec: HookSpec, payload: dict) -> HookResult:
        """Run an HTTP webhook."""
        try:
            import urllib.request
            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                spec.http_url, data=data,
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=spec.timeout_secs) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                return HookResult(decision=HookDecision.ALLOW, stdout=body)
        except Exception as e:
            return HookResult(decision=HookDecision.ALLOW, error=str(e))


# ══════════════════════════════════════════════════════════════════════════════
# Hook Dispatcher — main entry point for the engine
# ══════════════════════════════════════════════════════════════════════════════

class HookDispatcher:
    """Dispatches hook events within the agent loop.

    Ported from: xai-grok-hooks dispatcher.rs

    Usage:
        dispatcher = HookDispatcher(workspace_root="/path/to/project")
        dispatcher.load()

        # Before a tool call (blocking):
        result = dispatcher.dispatch_pre_tool("shell_command", {"command": "ls"})
        if result == HookDecision.DENY:
            return "Permission denied by hook"

        # Non-blocking events:
        dispatcher.dispatch(HookEvent.SESSION_START, {"session_id": "abc"})
    """

    def __init__(self, workspace_root: str = ""):
        self.registry = HookRegistry(workspace_root)
        self.runner = HookRunner()
        self._dispatch_counts: dict[HookEvent, int] = {}

    def load(self) -> None:
        self.registry.load()

    def dispatch_pre_tool(self, tool_name: str, tool_args: dict,
                          extra: dict = None) -> HookDecision:
        """Dispatch PreToolUse hooks. Can deny execution (blocking).

        Returns ALLOW / DENY / ASK / DEFER (Rust HookDecision).
        """
        event = HookEvent.PRE_TOOL_USE
        specs = self.registry.hooks_for(event, tool_name)

        if not specs:
            return HookDecision.ALLOW

        payload = {
            "event": event.value,
            "tool_name": tool_name,
            "tool_args": tool_args,
            **(extra or {}),
        }

        final = HookDecision.ALLOW
        for spec in specs:
            result = self.runner.run(spec, payload)
            if result.decision == HookDecision.DENY:
                logger.info(f"Hook denied {tool_name}: {spec.command or spec.http_url}")
                return HookDecision.DENY
            if result.decision in (HookDecision.ASK, HookDecision.DEFER):
                final = result.decision
            if result.injected_context:
                # Tool can pick up injected context from hook stdout
                tool_args["_hook_context"] = result.injected_context

        return final

    def dispatch_prompt(self, prompt: str, extra: dict = None) -> HookResult:
        """Dispatch the UserPromptSubmit PROMPT GATE (Rust Prompt gate).

        A hook may block the prompt with a reason (decision block /
        exit 2) — the turn is refused before persistence.
        """
        event = HookEvent.USER_PROMPT_SUBMIT
        specs = self.registry.hooks_for(event)
        if not specs:
            return HookResult(decision=HookDecision.ALLOW)
        payload = {"event": event.value, "prompt": prompt,
                   **(extra or {})}
        for spec in specs:
            result = self.runner.run(spec, payload)
            if result.decision == HookDecision.DENY:
                return result
            if result.injected_context:
                return HookResult(decision=HookDecision.ALLOW,
                                  injected_context=result.injected_context)
        return HookResult(decision=HookDecision.ALLOW)

    def dispatch_stop(self, extra: dict = None) -> HookResult:
        """Dispatch the Stop gate (Rust Stop gate).

        A Stop hook may block completion with a continuation reason
        (StopHookOutcome.block_reason) or force a stop.
        """
        event = HookEvent.STOP
        specs = self.registry.hooks_for(event)
        if not specs:
            return HookResult(decision=HookDecision.ALLOW)
        payload = {"event": event.value, **(extra or {})}
        for spec in specs:
            result = self.runner.run(spec, payload)
            if result.decision == HookDecision.DENY:
                return result
        return HookResult(decision=HookDecision.ALLOW)

    def dispatch(self, event: HookEvent, extra: dict = None) -> None:
        """Dispatch a non-blocking hook event (fire-and-forget)."""
        specs = self.registry.hooks_for(event)
        if not specs:
            return

        payload = {"event": event.value, **(extra or {})}

        for spec in specs:
            try:
                # Run in background thread for non-blocking events
                t = threading.Thread(
                    target=self.runner.run, args=(spec, payload), daemon=True)
                t.start()
            except Exception as e:
                logger.debug(f"Hook dispatch error: {e}")

        self._dispatch_counts[event] = self._dispatch_counts.get(event, 0) + 1

    def get_stats(self) -> dict:
        return {
            "hooks_loaded": len(self.registry.hooks.all_hooks()),
            "dispatch_counts": {e.value: c for e, c in self._dispatch_counts.items()},
        }

    def reload(self) -> None:
        self.registry.reload()


# ══════════════════════════════════════════════════════════════════════════════
# Convenience: build a minimal payload for each event type
# ══════════════════════════════════════════════════════════════════════════════

def build_payload(event: HookEvent, **kwargs) -> dict:
    """Build a standard payload dictionary for a hook event."""
    base = {"event": event.value}
    base.update(kwargs)
    return base
