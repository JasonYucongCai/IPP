# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/claude/settings.py — .claude/settings.json loader (Claude Code port)

Reference surface: Claude Code reads project `.claude/settings.json`
(and `~/.claude/settings.json`) with the shape:

    {
      "permissions": {
        "allow": ["Bash(git commit:*)", "Read(/tmp/*)"],
        "deny":  ["Bash(rm -rf /*)"],
        "ask":   ["Edit(**/*.env)"]
      },
      "hooks": { ... }              # passed through to the hook system
    }

Permission rules use Claude's pattern syntax: ToolName(pattern) where
the pattern is a shell-style glob over the tool's primary argument.
Rules are checked BEFORE the permission-mode table — an explicit
allow/deny beats mode logic (the real Claude Code precedence).
"""

from __future__ import annotations

import fnmatch
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("codex.claude.settings")


@dataclass
class PermissionRule:
    """One permission rule: tool + glob pattern over the primary arg."""
    tool: str
    pattern: str = "*"
    action: str = "ask"        # allow | deny | ask

    # Claude tool name → platform tool name aliases
    TOOL_ALIASES = {
        "bash": "shell_command",
        "run_terminal_command": "shell_command",
        "read": "read_file",
        "write": "write_file",
        "edit": "replace_string",
        "multiedit": "multi_replace_string",
        "glob": "search_files",
        "grep": "grep_search",
        "ls": "list_directory",
        "notebookedit": "edit_notebook",
        "task": "spawn_agent",
        "todowrite": "manage_todo_list",
        "websearch": "web_search",
        "webfetch": "fetch_webpage",
    }

    @classmethod
    def parse(cls, rule: str, action: str) -> Optional["PermissionRule"]:
        rule = rule.strip()
        if not rule:
            return None
        if "(" in rule and rule.endswith(")"):
            tool, _, pattern = rule.partition("(")
            return cls(tool=tool.strip(), pattern=pattern[:-1].strip(),
                       action=action)
        return cls(tool=rule, pattern="*", action=action)

    def _tool_matches(self, tool_name: str) -> bool:
        name = (tool_name or "").strip().lower()
        key = self.tool.strip().lower()
        expanded = {name, key}
        for alias, target in self.TOOL_ALIASES.items():
            if key == alias:
                expanded.add(target)
            if key == target:
                expanded.add(alias)
        return key in expanded or key == name

    def matches(self, tool_name: str, args: dict) -> bool:
        if not self._tool_matches(tool_name):
            return False
        if self.pattern == "*":
            return True
        # The primary argument is the tool's first string argument —
        # the Claude convention (command for Bash, path for Read/Edit...).
        primary = ""
        for key in ("command", "path", "file_path", "pattern", "query",
                    "directory", "name", "url", "task"):
            if key in args:
                primary = str(args[key])
                break
        # Claude pattern semantics: `Bash(git commit:*)` requires the
        # text before ':' as a literal prefix, then globs the remainder.
        if ":" in self.pattern:
            prefix, _, suffix = self.pattern.partition(":")
            if not primary.startswith(prefix):
                return False
            return fnmatch.fnmatch(primary[len(prefix):], suffix or "*")
        return fnmatch.fnmatch(primary, self.pattern)

    def to_dict(self) -> dict:
        return {"tool": self.tool, "pattern": self.pattern,
                "action": self.action}


@dataclass
class ClaudeSettings:
    """Parsed settings.json content."""
    permissions: dict = field(default_factory=lambda: {
        "allow": [], "deny": [], "ask": []})
    hooks: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)
    source_path: str = ""

    def rules(self, action: str) -> list:
        raw = self.permissions.get(action, [])
        rules = []
        for rule in raw:
            if isinstance(rule, str):
                parsed = PermissionRule.parse(rule, action)
                if parsed:
                    rules.append(parsed)
            elif isinstance(rule, dict):
                tool = rule.get("tool", rule.get("name", "*"))
                rules.append(PermissionRule(
                    tool=tool,
                    pattern=rule.get("pattern", "*"),
                    action=rule.get("action", action)))
        return rules

    def check(self, tool_name: str, args: dict) -> Optional[str]:
        """Evaluate rules in Claude precedence: deny > allow > ask.

        Returns None when no rule matches (fall through to mode logic).
        """
        for rule in self.rules("deny"):
            if rule.matches(tool_name, args):
                return "deny"
        for rule in self.rules("allow"):
            if rule.matches(tool_name, args):
                return "allow"
        for rule in self.rules("ask"):
            if rule.matches(tool_name, args):
                return "ask"
        return None


class ClaudeSettingsLoader:
    """Loads project + user settings.json (project wins per-key)."""

    def __init__(self, workspace_root: str = ""):
        self._workspace_root = workspace_root

    def settings_paths(self) -> list[str]:
        paths = []
        if self._workspace_root:
            paths.append(os.path.join(self._workspace_root, ".claude",
                                      "settings.json"))
        paths.append(os.path.join(os.path.expanduser("~"), ".claude",
                                  "settings.json"))
        return paths

    def load(self) -> ClaudeSettings:
        """Merge user settings under project settings (project wins)."""
        merged: ClaudeSettings = ClaudeSettings()
        for path in self.settings_paths():
            if not os.path.isfile(path):
                continue
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, json.JSONDecodeError) as e:
                logger.warning("settings.json unreadable %s: %s", path, e)
                continue
            permissions = data.get("permissions", {})
            for action in ("allow", "deny", "ask"):
                merged.permissions[action].extend(
                    permissions.get(action, []))
            merged.hooks.update(data.get("hooks", {}))
            merged.raw.update(data)
            merged.source_path = path
        return merged

    def load_hook_config(self) -> dict:
        """The hooks section passthrough for the hook system."""
        return self.load().hooks
