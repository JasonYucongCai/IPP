"""
mcp API — decentralized module interface for the MCP client & discovery.

This is the SINGLE public entry point for the MCP module.
All other modules should import from here, never from internal files.

Exports:
  • MCPClient      — JSON-RPC 2.0 stdio client for external tool servers.
                      Supports connect_and_register() and disconnect().
  • McpDiscovery   — Server discovery from workspace configs
  • McpServerDefinition — Server configuration dataclass
"""

from mcp.client import MCPClient
from mcp.discovery import McpDiscovery, McpServerDefinition

__all__ = ["MCPClient", "McpDiscovery", "McpServerDefinition"]
