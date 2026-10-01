# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/claude/skills.py — Agent Skills loader (Claude Code SKILL.md port)

Reference surface: claude-code-main/plugins/*/skills/*/SKILL.md —
skills are Markdown knowledge packs with YAML frontmatter:

    ---
    name: frontend-design
    description: Create distinctive, production-grade frontend ...
    ---
    <instructions>

Claude Code auto-invokes a skill when its description matches the
task; the loader realizes the discovery + prompt injection:
  • project-level:  <workspace>/.claude/skills/*/SKILL.md
  • user-level:     ~/.claude/skills/*/SKILL.md
  • plugin payload: <plugin>/skills/*/SKILL.md

The engine injects a compact catalog (name + description) into the
system prompt so the model knows what is available — the real Claude
Code behavior — and materializes a full skill on request.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

logger = logging.getLogger("codex.claude.skills")

FRONTMATTER_RE = re.compile(
    r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.DOTALL)


@dataclass
class Skill:
    """One SKILL.md skill pack."""
    name: str = ""
    description: str = ""
    body: str = ""
    source_path: str = ""
    references: dict = field(default_factory=dict)  # ref name → content

    @classmethod
    def from_markdown(cls, text: str, source_path: str = "") -> "Skill":
        m = FRONTMATTER_RE.match(text.strip())
        meta: dict = {}
        body = text
        if m:
            for line in m.group(1).splitlines():
                if ":" in line:
                    key, _, value = line.partition(":")
                    meta[key.strip()] = value.strip().strip('"\'')
            body = m.group(2).strip()
        return cls(
            name=meta.get("name", ""),
            description=meta.get("description", ""),
            body=body,
            source_path=source_path,
        )

    def to_catalog_entry(self) -> str:
        """Compact prompt catalog line (real Claude Code style)."""
        return f"- {self.name}: {self.description}"

    def materialize(self) -> str:
        """Full skill payload for prompt injection."""
        parts = [f"# Skill: {self.name}", "", self.body]
        for ref_name, ref_text in self.references.items():
            parts.append(f"\n## Reference: {ref_name}\n{ref_text}")
        return "\n".join(parts)


class SkillLoader:
    """Discovers skills from project, user, and plugin locations."""

    def __init__(self, workspace_root: str = ""):
        self._workspace_root = workspace_root
        self._skills: dict[str, Skill] = {}

    # ── discovery paths ─────────────────────────────────────────────────

    def discovery_roots(self) -> list[Path]:
        roots: list[Path] = []
        if self._workspace_root:
            roots.append(Path(self._workspace_root) / ".claude" / "skills")
        roots.append(Path.home() / ".claude" / "skills")
        return roots

    def load(self, extra_roots: Optional[list] = None) -> int:
        """Load all SKILL.md packs. Returns the skill count."""
        self._skills.clear()
        roots = self.discovery_roots()
        for extra in (extra_roots or []):
            p = Path(extra)
            if p.is_dir() and p not in roots:
                roots.append(p)
        for root in roots:
            self._load_root(root)
        logger.info("loaded %d Claude skills", len(self._skills))
        return len(self._skills)

    def _load_root(self, root: Path) -> None:
        if not root.is_dir():
            return
        for skill_dir in sorted(root.iterdir()):
            skill_md = skill_dir / "SKILL.md"
            if not skill_md.is_file():
                continue
            try:
                text = skill_md.read_text(encoding="utf-8",
                                          errors="replace")
                skill = Skill.from_markdown(text, source_path=str(skill_md))
                if not skill.name:
                    skill.name = skill_dir.name
                # references/ subfolder
                ref_dir = skill_dir / "references"
                if ref_dir.is_dir():
                    for ref in sorted(ref_dir.glob("*.md")):
                        try:
                            skill.references[ref.stem] = ref.read_text(
                                encoding="utf-8", errors="replace")
                        except OSError:
                            continue
                self._skills[skill.name] = skill
            except OSError as e:
                logger.warning("failed loading skill %s: %s", skill_dir, e)

    # ── query ───────────────────────────────────────────────────────────

    def get(self, name: str) -> Optional[Skill]:
        return self._skills.get(name)

    def list_all(self) -> list[Skill]:
        return sorted(self._skills.values(), key=lambda s: s.name)

    def __len__(self) -> int:
        return len(self._skills)

    # ── prompt sections ─────────────────────────────────────────────────

    def catalog_section(self) -> str:
        """The skills catalog injected into the system prompt.

        Real Claude Code: the model sees skill names + descriptions and
        may invoke a skill when one matches the task.
        """
        if not self._skills:
            return ""
        lines = ["## Available skills",
                 "Invoke a skill when its description matches the task. "
                 "When you invoke one, follow its instructions exactly."]
        lines.extend(s.to_catalog_entry()
                     for s in self.list_all() if s.name)
        return "\n".join(lines)

    def match(self, task_text: str) -> Optional[Skill]:
        """Naive keyword match — description tokens against the task."""
        best: Optional[Skill] = None
        best_score = 0
        task_lower = task_text.lower()
        for skill in self.list_all():
            if not skill.description:
                continue
            tokens = {t.strip(".,;:()")
                      for t in skill.description.lower().split()
                      if len(t.strip(".,;:()")) > 3}
            score = sum(1 for t in tokens if t in task_lower)
            if score > best_score:
                best, best_score = skill, score
        return best if best_score >= 2 else None
