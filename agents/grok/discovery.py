# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/discovery.py — Agent Discovery System (Grok-style)

Ported from Rust: xai-grok-agent/src/discovery.rs

Scans .grok/agents/*.md (and .claude/agents/*.md) for agent definitions.
Each file can have YAML frontmatter with AgentDefinition fields.

Also provides programmatic agent discovery through the built-in presets.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

from .definition import AgentDefinition, BUILTIN_AGENTS

logger = logging.getLogger("codex.grok.discovery")


# ══════════════════════════════════════════════════════════════════════════════
# Agent Discovery
# ══════════════════════════════════════════════════════════════════════════════

class AgentDiscovery:
    """Discovers agent definitions from config directories.

    Ported from: xai-grok-agent discovery.rs

    Search order:
      1. Built-in agents (always available)
      2. .grok/agents/*.md in workspace
      3. ~/.grok/agents/*.md in user home
      4. .claude/agents/*.md (compatibility)

    Usage:
        discovery = AgentDiscovery(workspace_root="/path/to/project")
        agents = discovery.discover_all()
        agent = discovery.find("my-custom-agent")
    """

    def __init__(self, workspace_root: str = ""):
        self.workspace_root = Path(workspace_root) if workspace_root else None
        self._cached_agents: Optional[dict[str, AgentDefinition]] = None

    # ── Discovery paths ─────────────────────────────────────────────

    @property
    def _grok_workspace_dir(self) -> Optional[Path]:
        if self.workspace_root:
            return self.workspace_root / ".grok" / "agents"
        return None

    @property
    def _grok_user_dir(self) -> Optional[Path]:
        home = Path.home()
        return home / ".grok" / "agents"

    @property
    def _claude_workspace_dir(self) -> Optional[Path]:
        if self.workspace_root:
            return self.workspace_root / ".claude" / "agents"
        return None

    # ── Discovery ───────────────────────────────────────────────────

    def discover_all(self, force: bool = False) -> dict[str, AgentDefinition]:
        """Discover all available agent definitions.

        Returns dict of {agent_id: AgentDefinition}.
        Built-in agents are always included.
        """
        if self._cached_agents is not None and not force:
            return self._cached_agents

        agents = dict(BUILTIN_AGENTS)  # Start with built-ins

        # Scan .grok/agents/*.md in workspace
        for path in [self._grok_workspace_dir, self._grok_user_dir,
                     self._claude_workspace_dir]:
            if path and path.exists():
                for md_file in path.glob("*.md"):
                    try:
                        agent_def = self._parse_agent_file(md_file)
                        if agent_def:
                            agents[agent_def.name] = agent_def
                            logger.debug(f"Discovered agent: {agent_def.name} from {md_file}")
                    except Exception as e:
                        logger.warning(f"Failed to parse {md_file}: {e}")

        self._cached_agents = agents
        return agents

    def find(self, name: str) -> Optional[AgentDefinition]:
        """Find an agent by name."""
        agents = self.discover_all()
        return agents.get(name)

    def list_names(self) -> list[str]:
        """List all available agent names."""
        return list(self.discover_all().keys())

    def list_api(self) -> list[dict]:
        """List agents as API-compatible dictionaries."""
        agents = self.discover_all()
        return [
            {
                "id": name,
                "name": agent.name,
                "description": agent.description,
                "toolset_preset": agent.toolset_preset,
                "permission_mode": agent.permission_mode.value,
                "tool_count": len(agent.tools) if agent.tools else 0,
                "builtin": name in BUILTIN_AGENTS,
            }
            for name, agent in agents.items()
        ]

    # ── Parsing ─────────────────────────────────────────────────────

    def _parse_agent_file(self, filepath: Path) -> Optional[AgentDefinition]:
        """Parse a .md file with optional YAML frontmatter into an AgentDefinition.

        Expected format:
            ---
            name: my-agent
            description: My custom agent
            toolset_preset: explore
            permission_mode: accept_edits
            ---
            # Optional markdown body (becomes prompt_body)
        """
        content = filepath.read_text(encoding="utf-8")

        # Parse YAML frontmatter if present
        frontmatter = {}
        body = content

        if content.startswith("---"):
            parts = content.split("---", 2)
            if len(parts) >= 3:
                try:
                    import yaml
                    frontmatter = yaml.safe_load(parts[1]) or {}
                except ImportError:
                    # Fallback: simple key: value parsing
                    frontmatter = self._parse_simple_frontmatter(parts[1])
                body = parts[2].strip()

        if not frontmatter:
            return None

        # Build AgentDefinition
        name = frontmatter.get("name", filepath.stem)
        agent_def = AgentDefinition(
            name=name,
            description=frontmatter.get("description", f"Custom agent: {name}"),
            toolset_preset=frontmatter.get("toolset_preset", "grok-build"),
            tools=frontmatter.get("tools", []),
            disallowed_tools=frontmatter.get("disallowed_tools", []),
            permission_mode=frontmatter.get("permission_mode", "default"),
            prompt_body=body if body else frontmatter.get("prompt_body"),
            skill_names=frontmatter.get("skill_names", []),
            carries_task_completion_discipline=frontmatter.get(
                "carries_task_completion_discipline", True),
        )
        return agent_def

    def _parse_simple_frontmatter(self, text: str) -> dict:
        """Simple key: value parser when yaml is not available."""
        result = {}
        for line in text.strip().split("\n"):
            line = line.strip()
            if ":" in line and not line.startswith("#"):
                key, _, value = line.partition(":")
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                # Handle lists: "key: [a, b, c]"
                if value.startswith("[") and value.endswith("]"):
                    value = [v.strip().strip('"').strip("'")
                            for v in value[1:-1].split(",") if v.strip()]
                result[key] = value
        return result

    def invalidate_cache(self) -> None:
        """Clear the discovery cache."""
        self._cached_agents = None
