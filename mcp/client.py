# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
MCP Client — Model Context Protocol for external tool servers.

Implements JSON-RPC 2.0 over stdio:
  1. initialize — handshake with protocol version and capabilities
  2. tools/list — discover available tools from the server
  3. tools/call — invoke a tool with arguments

Connected tools are registered in the global TOOL_MAP and become
available to the CodexEngine for use during agentic loops.

Tool names are prefixed as:  mcp__{server_name}__{tool_name}
"""

import json
import os
import subprocess
import time
import threading


class MCPClient:
    """
    Manages connections to MCP-compatible tool servers.

    Each server is launched as a subprocess via the specified command.
    Communication happens over stdin/stdout using JSON-RPC 2.0.
    """

    @staticmethod
    def connect_and_register(engine, name: str, command: str = None,
                              env: dict = None) -> dict:
        """
        Connect to an MCP server and register its tools with the engine.

        Args:
            engine: The CodexEngine instance to register tools with.
            name: Logical name for this MCP server (used in tool prefix).
            command: Shell command to launch the MCP server process.
            env: Optional extra environment variables.

        Returns:
            dict with 'ok' (bool) and optional 'error', 'tool_count'.
        """
        if not command:
            return {"ok": False, "error": "Need command to launch MCP server"}

        try:
            proc = subprocess.Popen(
                command, shell=True,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True,
                env={**os.environ, **(env or {})}
            )

            # ── JSON-RPC initialize ────────────────────────────────────
            init_req = json.dumps({
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "clientInfo": {"name": "codex-local", "version": "3.0"}
                }
            }) + "\n"
            proc.stdin.write(init_req); proc.stdin.flush()

            # Read initialize response
            deadline = time.time() + 10
            while time.time() < deadline:
                line = proc.stdout.readline()
                if not line: break
                try:
                    if json.loads(line).get("id") == 1:
                        break
                except:
                    continue

            # ── tools/list ──────────────────────────────────────────────
            list_req = json.dumps({
                "jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}
            }) + "\n"
            proc.stdin.write(list_req); proc.stdin.flush()

            tools = []
            deadline = time.time() + 10
            while time.time() < deadline:
                line = proc.stdout.readline()
                if not line: break
                try:
                    data = json.loads(line)
                    if data.get("id") == 2:
                        for tool in data.get("result", {}).get("tools", []):
                            full_name = f"mcp__{name}__{tool['name']}"
                            tools.append({
                                "server": name,
                                "name": tool["name"],
                                "full_name": full_name,
                                "description": tool.get("description", ""),
                                "input_schema": tool.get("inputSchema",
                                    {"type": "object", "properties": {}}),
                            })
                        break
                except:
                    continue

            engine._mcp_tools = tools
            engine._mcp_processes[name] = proc

            # Register each tool handler
            for t in tools:
                engine._register_mcp_tool_handler(
                    name, t["name"], t["full_name"], proc
                )

            return {"ok": True, "tool_count": len(tools), "tools": tools}

        except Exception as e:
            return {"ok": False, "error": str(e)}

    @staticmethod
    def disconnect(engine, name: str) -> dict:
        """
        Disconnect from an MCP server and remove its tools.

        Args:
            engine: The CodexEngine instance.
            name: Server name to disconnect.

        Returns:
            dict with 'ok' (bool).
        """
        proc = engine._mcp_processes.pop(name, None)
        if proc:
            try:
                proc.stdin.close()
                proc.stdout.close()
                proc.stderr.close()
                proc.terminate()
                proc.wait(timeout=5)
            except:
                proc.kill()

        # Remove tools from this server
        engine._mcp_tools = [
            t for t in engine._mcp_tools
            if t["server"] != name
        ]

        # Remove tool handlers from TOOL_MAP
        from tools import TOOL_MAP as _tool_map
        keys_to_remove = [
            k for k in _tool_map
            if k.startswith(f"mcp__{name}__")
        ]
        for k in keys_to_remove:
            del _tool_map[k]

        return {"ok": True}
