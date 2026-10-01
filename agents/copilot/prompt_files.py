# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/copilot/prompt_files.py — Prompt files (VS Code port)

Port of vscode-main/.../chat/common/promptSyntax/promptFileParser.ts +
computeAutomaticInstructions.ts:

  .prompt.md / .instructions.md / .agent.md / .skill.md — Markdown files
  with YAML frontmatter:

    ---
    description: What this prompt file does
    model: <model id hint>
    tools: toolA, toolB        (allowed tools)
    argumentHint: <hint>
    ---
    <body>

computeAutomaticInstructions: collects .instructions.md / skills whose
description matches the active context and appends them to the request.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

logger = logging.getLogger("codex.prompt_files")

FRONTMATTER_RE = re.compile(
    r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.DOTALL)


import enum


class PromptFileType(enum.Enum):
    Prompt = ".prompt.md"
    Instructions = ".instructions.md"
    Agent = ".agent.md"
    Skill = ".skill.md"

    @classmethod
    def from_filename(cls, name: str) -> Optional["PromptFileType"]:
        lower = name.lower()
        if lower == "skill.md":
            return cls.Skill
        for kind in cls:
            if lower.endswith(kind.value):
                return kind
        return None


@dataclass
class PromptHeader:
    """Port of PromptHeader — the YAML frontmatter."""
    description: str = ""
    model: str = ""
    tools: list = field(default_factory=list)
    allowed_tools: list = field(default_factory=list)
    argument_hint: str = ""
    raw: dict = field(default_factory=dict)


@dataclass
class ParsedPromptFile:
    """Port of ParsedPromptFile."""
    uri: str = ""
    kind: PromptFileType = PromptFileType.Prompt
    header: PromptHeader = field(default_factory=PromptHeader)
    body: str = ""


def _parse_frontmatter(text: str) -> tuple[dict, str]:
    m = FRONTMATTER_RE.match(text.strip())
    if not m:
        return {}, text
    meta: dict = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip().strip('"\'')
    return meta, m.group(2).strip()


def parse_prompt_file(text: str, uri: str = "") -> ParsedPromptFile:
    """Port of PromptFileParser.parse."""
    meta, body = _parse_frontmatter(text)
    kind = (PromptFileType.from_filename(Path(uri).name)
            if uri else None) or PromptFileType.Prompt
    tools = []
    for key in ("tools", "allowedTools", "allowed_tools"):
        if meta.get(key):
            tools = [t.strip() for t in meta[key].split(",") if t.strip()]
            break
    header = PromptHeader(
        description=meta.get("description", ""),
        model=meta.get("model", ""),
        tools=tools,
        allowed_tools=list(tools),
        argument_hint=meta.get("argumentHint", ""),
        raw=meta)
    return ParsedPromptFile(uri=uri, kind=kind, header=header, body=body)


DEFAULT_EXCLUDED_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", ".ipp_audit",
    "site-packages", "dist", "build",
    # Vendored third-party source trees in this platform's workspace
    # convention (checked against the active project, not copied from
    # the repositories under analysis):
    "vscode-main", "codex-main", "claude-code-main", "grok-build-main",
}

MAX_INSTRUCTION_FILE_CHARS = 30_000
MAX_TOTAL_INSTRUCTION_CHARS = 60_000


def find_prompt_files(workspace_root: str,
                      kind: Optional[PromptFileType] = None,
                      max_depth: int = 4,
                      excluded_dirs: Optional[set] = None,
                      ) -> list[str]:
    """Discover prompt files under the workspace (computeAutomaticInstructions).

    Vendored third-party trees (excluded_dirs, plus any directory ending
    in '-main' — this platform's vendored-tree convention) are skipped.
    """
    results: list[str] = []
    root = Path(workspace_root)
    if not root.is_dir():
        return results
    excluded = set(DEFAULT_EXCLUDED_DIRS)
    if excluded_dirs:
        excluded |= set(excluded_dirs)

    def is_excluded(name: str) -> bool:
        return name in excluded or name.lower().endswith("-main")

    for current, dirs, files in os.walk(root):
        rel = Path(current).relative_to(root)
        depth = len(rel.parts)
        dirs[:] = [d for d in dirs if not is_excluded(d)
                   and depth < max_depth]
        if depth >= max_depth:
            dirs[:] = []
        for name in files:
            parsed_kind = PromptFileType.from_filename(name)
            if parsed_kind is None:
                continue
            if kind is not None and parsed_kind != kind:
                continue
            results.append(str(Path(current) / name))
    return sorted(results)


@dataclass
class AutomaticInstructions:
    """The computed instructions bundle for one request."""
    content: str = ""
    files: list = field(default_factory=list)   # ParsedPromptFile[]

    @property
    def is_empty(self) -> bool:
        return not self.content


def compute_automatic_instructions(
        workspace_root: str,
        prompt_text: str = "",
        active_files: Optional[list] = None,
        include_skills: bool = True) -> AutomaticInstructions:
    """Port of ComputeAutomaticInstructions.

    Collects .instructions.md files (and .skill.md files whose
    description keywords match the prompt) and joins their bodies.
    """
    result = AutomaticInstructions()
    root = Path(workspace_root)
    if not root.is_dir():
        return result
    # find_prompt_files discovers the workspace .instructions.md itself
    candidates = find_prompt_files(workspace_root)

    sections: list[str] = []
    total_chars = 0
    for path in candidates:
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if len(text) > MAX_INSTRUCTION_FILE_CHARS:
            text = text[:MAX_INSTRUCTION_FILE_CHARS] + "\n...[truncated]"
        parsed = parse_prompt_file(text, uri=path)
        if parsed.kind == PromptFileType.Skill and not include_skills:
            continue
        if parsed.kind == PromptFileType.Skill and parsed.header.description:
            # Keyword match: description tokens against the prompt
            tokens = {t.strip(".,;:()").lower()
                      for t in parsed.header.description.split()
                      if len(t.strip(".,;:()")) > 3}
            if prompt_text and not any(
                    t in prompt_text.lower() for t in tokens):
                continue
        if parsed.body.strip():
            section = (
                f"# {Path(path).name}\n"
                + (f"{parsed.header.description}\n\n"
                   if parsed.header.description else "")
                + parsed.body)
            if total_chars + len(section) > MAX_TOTAL_INSTRUCTION_CHARS:
                break   # total budget reached — stop collecting
            sections.append(section)
            total_chars += len(section)
            result.files.append(parsed)
    result.content = "\n\n".join(sections)
    return result
