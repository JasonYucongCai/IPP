# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/grok/workflow_tool.py — Workflow tool (grok-build xai-workflow port-lite)

Port of the Rhai workflow tool: multi-phase scripted workflows under
.grok/workflows/*.wf with frontmatter meta (name / description /
when_to_use) and phases. Python-lite: workflows are Markdown+YAML
step lists executed sequentially; the tool lists them and runs one.

Workflow file format (.grok/workflows/<name>.wf):

    ---
    name: release
    description: Run the release checklist
    when_to_use: when shipping a release
    ---
    ## Phase 1: Verify
    - Run the test suite
    - Check the changelog
    ## Phase 2: Ship
    - Tag the release
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from tools.copilot.tool_base import BaseTool, ToolContext, ToolResult

logger = logging.getLogger("codex.tools.workflow")

FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.DOTALL)
PHASE_RE = re.compile(r"^##\s+(.+)$", re.MULTILINE)


@dataclass
class Workflow:
    name: str = ""
    description: str = ""
    when_to_use: str = ""
    phases: list = field(default_factory=list)   # [{title, steps: []}]
    source_path: str = ""

    @classmethod
    def from_file(cls, path: str) -> Optional["Workflow"]:
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        m = FRONTMATTER_RE.match(text.strip())
        meta: dict = {}
        body = text
        if m:
            for line in m.group(1).splitlines():
                if ":" in line:
                    key, _, value = line.partition(":")
                    meta[key.strip()] = value.strip().strip('"\'')
            body = m.group(2)
        phases: list = []
        current: Optional[dict] = None
        for line in body.splitlines():
            phase_match = PHASE_RE.match(line)
            if phase_match:
                if current:
                    phases.append(current)
                current = {"title": phase_match.group(1).strip(), "steps": []}
            elif line.strip().startswith("- ") and current is not None:
                current["steps"].append(line.strip()[2:])
        if current:
            phases.append(current)
        return cls(name=meta.get("name", Path(path).stem),
                   description=meta.get("description", ""),
                   when_to_use=meta.get("when_to_use", ""),
                   phases=phases, source_path=path)


def discover_workflows(workspace_root: str) -> list:
    root = Path(workspace_root) / ".grok" / "workflows"
    if not root.is_dir():
        return []
    results = []
    for wf in sorted(root.glob("*.wf")):
        workflow = Workflow.from_file(str(wf))
        if workflow is not None:
            results.append(workflow)
    return results


class WorkflowTool(BaseTool):
    """List and run grok workflows (xai-workflow port-lite)."""

    tool_name = "workflow"
    display_name = "Workflow"
    tool_reference_name = "workflow"

    tool_schema = {
        "type": "object",
        "properties": {
            "name": {"type": "string",
                     "description": "Workflow name to run. Omit to list "
                                    "available workflows."},
        },
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        root = ctx.workspace_root or os.getcwd()
        workflows = discover_workflows(root)
        name = str(args.get("name", "")).strip()

        if not name:
            if not workflows:
                return ToolResult.ok(
                    content="No workflows defined. Add .wf files under "
                            ".grok/workflows/.")
            body = "\n".join(
                f"- {w.name}: {w.description or w.when_to_use}"
                for w in workflows)
            return ToolResult.ok(
                content=f"{len(workflows)} workflow(s) available:\n{body}",
                metadata={"workflows": [w.name for w in workflows]})

        workflow = next((w for w in workflows if w.name == name), None)
        if workflow is None:
            return ToolResult.fail(
                f"Unknown workflow '{name}'. Available: "
                f"{', '.join(w.name for w in workflows) or 'none'}")

        body = [f"# Workflow: {workflow.name}",
                f"{workflow.description}", ""]
        for i, phase in enumerate(workflow.phases, 1):
            body.append(f"## Phase {i}: {phase['title']}")
            body.extend(f"- {step}" for step in phase["steps"])
            body.append("")
        body.append("Execute the phases in order. After each phase, "
                    "verify its steps completed before continuing.")
        return ToolResult.ok(
            content="\n".join(body),
            metadata={"name": workflow.name,
                      "phases": len(workflow.phases),
                      "steps": sum(len(p["steps"])
                                   for p in workflow.phases)})
