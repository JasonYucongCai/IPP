# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
mcp/discovery.py — MCP Server Discovery

Copilot equivalent: mcpDiscovery.ts + discovery sources

Discovers MCP servers from multiple sources:
  - Workspace .vscode/mcp.json or .codex/mcp.json
  - Extension/plugin contributions
  - Manual registration via CLI
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger("codex.mcp.discovery")


@dataclass
class McpServerDefinition:
    """Definition of an MCP server to connect to."""
    name: str
    command: str
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    env_file: Optional[str] = None
    cwd: Optional[str] = None
    auto_start: bool = False
    sandbox_enabled: bool = False
    source: str = "manual"           # manual | workspace | extension | plugin
    metadata: dict[str, Any] = field(default_factory=dict)


class McpDiscovery:
    """Discovers MCP servers from various sources.

    Usage:
        discovery = McpDiscovery(workspace_root=".")
        servers = discovery.discover()
        for srv in servers:
            engine.load_mcp_server(srv.name, srv.command, srv.env)
    """

    def __init__(self, workspace_root: str = ""):
        self.workspace_root = workspace_root or os.getcwd()
        self._manual_servers: list[McpServerDefinition] = []

    def discover(self) -> list[McpServerDefinition]:
        """Discover all MCP servers from all sources."""
        servers: list[McpServerDefinition] = []

        # Source 1: Manual registration
        servers.extend(self._manual_servers)

        # Source 2: Workspace .codex/mcp.json
        servers.extend(self._discover_workspace())

        # Source 3: VS Code compatible .vscode/mcp.json
        servers.extend(self._discover_vscode_mcp())

        logger.info(f"Discovered {len(servers)} MCP server(s)")
        return servers

    def register_manual(self, name: str, command: str, args: list[str] = None,
                        env: dict = None, auto_start: bool = False) -> None:
        """Register a server manually."""
        self._manual_servers.append(McpServerDefinition(
            name=name, command=command, args=args or [],
            env=env or {}, auto_start=auto_start, source="manual",
        ))

    def _discover_workspace(self) -> list[McpServerDefinition]:
        """Discover from .codex/mcp.json."""
        config_path = os.path.join(self.workspace_root, ".codex", "mcp.json")
        return self._parse_mcp_config(config_path, "workspace")

    def _discover_vscode_mcp(self) -> list[McpServerDefinition]:
        """Discover from .vscode/mcp.json (VS Code compatibility)."""
        config_path = os.path.join(self.workspace_root, ".vscode", "mcp.json")
        return self._parse_mcp_config(config_path, "workspace")

    def _parse_mcp_config(self, path: str, source: str) -> list[McpServerDefinition]:
        """Parse an MCP configuration file."""
        if not os.path.exists(path):
            return []
        try:
            with open(path, "r", encoding="utf-8") as f:
                config = json.load(f)
        except Exception as e:
            logger.warning(f"Failed to parse MCP config {path}: {e}")
            return []

        servers = []
        mcp_servers = config.get("mcpServers", config.get("servers", {}))
        for name, srv_config in mcp_servers.items():
            if isinstance(srv_config, dict):
                servers.append(McpServerDefinition(
                    name=name,
                    command=srv_config.get("command", ""),
                    args=srv_config.get("args", []),
                    env=srv_config.get("env", {}),
                    env_file=srv_config.get("envFile"),
                    cwd=srv_config.get("cwd"),
                    auto_start=srv_config.get("autoStart", False),
                    source=source,
                ))

        return servers

    def get_summary(self) -> dict[str, Any]:
        servers = self.discover()
        return {
            "total": len(servers),
            "servers": [
                {
                    "name": s.name,
                    "command": s.command,
                    "source": s.source,
                    "auto_start": s.auto_start,
                }
                for s in servers
            ],
        }
