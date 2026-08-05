# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/grok/monitor_tools.py — File System & Process Monitor Tools (Grok-style)

Ported from Rust: xai-grok-tools/implementations/grok_build/monitor/

These tools allow the agent to monitor long-running tasks:
  - monitor_start: Watch a file/process for changes
  - monitor_check: Check the current status of a monitor
  - monitor_stop: Stop monitoring

Use case: "Run this build and let me know when it's done"
          "Watch this log file for errors"
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

from tools.copilot.tool_base import BaseTool, ToolContext, ToolResult


# In-memory monitor store (per-session)
_monitors: dict[str, dict] = {}


@dataclass
class MonitorConfig:
    """Configuration for a file/process monitor."""
    monitor_id: str = ""
    target: str = ""         # File path or process name
    monitor_type: str = "file"  # "file" or "process"
    check_interval: float = 5.0  # Seconds between checks
    started_at: float = field(default_factory=time.time)
    last_check: float = 0.0
    status: str = "running"     # running, done, failed, stopped
    result: str = ""


class MonitorStartTool(BaseTool):
    """Start monitoring a file or process for changes/completion.

    The agent can start a monitor, do other work, and check back later.
    This is useful for watching builds, tests, log files, etc.

    Ported from: Grok's monitor tool.
    """

    tool_name = "monitor_start"
    display_name = "Start Monitor"
    tool_reference_name = "monitorStart"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {
            "target": {
                "type": "string",
                "description": "File path to watch or process name/pattern to monitor.",
            },
            "monitor_type": {
                "type": "string",
                "enum": ["file", "process"],
                "description": "Type of monitoring: 'file' watches a file for changes, 'process' watches a process completion.",
            },
            "check_interval": {
                "type": "number",
                "description": "How often to check for changes (in seconds). Default: 5.",
            },
            "description": {
                "type": "string",
                "description": "Human-readable description of what this monitor watches for.",
            },
        },
        "required": ["target", "monitor_type"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        target = args.get("target", "")
        monitor_type = args.get("monitor_type", "file")
        check_interval = args.get("check_interval", 5.0)
        description = args.get("description", f"Monitor {monitor_type}: {target}")

        if not target:
            return ToolResult.fail("'target' is required")

        monitor_id = uuid.uuid4().hex[:8]

        monitor = {
            "id": monitor_id,
            "target": target,
            "type": monitor_type,
            "check_interval": check_interval,
            "description": description,
            "started_at": time.time(),
            "last_check": 0.0,
            "status": "running",
            "result": "",
        }
        _monitors[monitor_id] = monitor

        import os
        target_exists = os.path.exists(target) if monitor_type == "file" else "unknown"

        lines = [
            f"# 🔍 Monitor Started",
            f"**ID**: `{monitor_id}`",
            f"**Type**: {monitor_type}",
            f"**Target**: `{target}`",
            f"**Check interval**: {check_interval}s",
            f"**Target exists**: {target_exists}",
            "",
            f"Use `monitor_check` with ID `{monitor_id}` to check status.",
            f"Use `monitor_stop` with ID `{monitor_id}` to stop monitoring.",
        ]

        return ToolResult.ok(
            content="\n".join(lines),
            metadata={"monitor_id": monitor_id, "target": target},
        )


class MonitorCheckTool(BaseTool):
    """Check the status of an active monitor.

    For file monitors: checks if the file has been modified.
    For process monitors: checks if the process is still running.
    """

    tool_name = "monitor_check"
    display_name = "Check Monitor"
    tool_reference_name = "monitorCheck"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {
            "monitor_id": {
                "type": "string",
                "description": "Monitor ID from monitor_start. Omit to list all monitors.",
            },
        },
        "required": [],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        monitor_id = args.get("monitor_id", "")

        if monitor_id:
            monitor = _monitors.get(monitor_id)
            if not monitor:
                return ToolResult.fail(f"Monitor '{monitor_id}' not found. Use monitor_start first.")

            import os
            target = monitor["target"]
            monitor_type = monitor["type"]

            elapsed = time.time() - monitor["started_at"]
            status_info = ""

            if monitor_type == "file":
                if os.path.exists(target):
                    mtime = os.path.getmtime(target)
                    mtime_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(mtime))
                    size = os.path.getsize(target)
                    status_info = f"File exists | Size: {size:,} bytes | Modified: {mtime_str}"
                else:
                    status_info = "File does not exist (yet)"
                    monitor["status"] = "waiting"
            elif monitor_type == "process":
                # Simple check: try tasklist on Windows, ps on Unix
                try:
                    import subprocess
                    if os.name == "nt":
                        r = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {target}"],
                                          capture_output=True, text=True, timeout=5)
                        if target.lower() in r.stdout.lower():
                            status_info = f"Process '{target}' is running"
                        else:
                            status_info = f"Process '{target}' is NOT running (may have completed)"
                            monitor["status"] = "done"
                    else:
                        r = subprocess.run(["pgrep", "-f", target],
                                          capture_output=True, timeout=5)
                        if r.returncode == 0:
                            status_info = f"Process '{target}' is running"
                        else:
                            status_info = f"Process '{target}' is NOT running (may have completed)"
                            monitor["status"] = "done"
                except Exception:
                    status_info = "Could not check process status"

            monitor["last_check"] = time.time()

            lines = [
                f"# 🔍 Monitor: `{monitor_id}`",
                f"**Target**: `{target}`",
                f"**Type**: {monitor_type}",
                f"**Status**: {monitor['status']}",
                f"**Elapsed**: {elapsed:.1f}s",
                f"**Info**: {status_info}",
            ]

            return ToolResult.ok(content="\n".join(lines),
                               metadata={"monitor_id": monitor_id, "status": monitor["status"]})

        # List all monitors
        if not _monitors:
            return ToolResult.ok(content="# 🔍 Monitors\n\nNo active monitors.\n\nUse `monitor_start` to begin monitoring.")

        lines = ["# 🔍 Active Monitors\n"]
        for mid, m in _monitors.items():
            elapsed = time.time() - m["started_at"]
            status_icon = {"running": "🟢", "done": "✅", "waiting": "⏳", "stopped": "🛑", "failed": "❌"}.get(m["status"], "❓")
            lines.append(f"{status_icon} `{mid}` — {m['type']}: `{m['target']}` ({elapsed:.0f}s) — {m['status']}")

        return ToolResult.ok(
            content="\n".join(lines),
            metadata={"monitor_count": len(_monitors)},
        )


class MonitorStopTool(BaseTool):
    """Stop an active monitor."""

    tool_name = "monitor_stop"
    display_name = "Stop Monitor"
    tool_reference_name = "monitorStop"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {
            "monitor_id": {
                "type": "string",
                "description": "Monitor ID to stop.",
            },
        },
        "required": ["monitor_id"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        monitor_id = args.get("monitor_id", "")

        monitor = _monitors.pop(monitor_id, None)
        if not monitor:
            return ToolResult.fail(f"Monitor '{monitor_id}' not found.")

        elapsed = time.time() - monitor["started_at"]
        return ToolResult.ok(
            content=f"# 🛑 Monitor Stopped\n"
                    f"**ID**: `{monitor_id}`\n"
                    f"**Target**: `{monitor['target']}`\n"
                    f"**Duration**: {elapsed:.1f}s\n"
                    f"**Final status**: {monitor['status']}",
            metadata={"monitor_id": monitor_id, "duration": elapsed},
        )
