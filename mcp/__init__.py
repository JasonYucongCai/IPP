# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
# MCP package — IPP v0.2.8 public surface
from mcp.ipp_executor import (
    MCPClient, McpDiscovery, McpServerDefinition,
    # IPP v0.2.2 surface
    ipp_definition, ipp_executor, execute_ipp, register_ipp,
)

__all__ = ["MCPClient", "McpDiscovery", "McpServerDefinition",
           "ipp_definition", "ipp_executor", "execute_ipp", "register_ipp"]
