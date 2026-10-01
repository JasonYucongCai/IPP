# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
r"""
agents/copilot/request_parser.py — Chat request parser (VS Code port)

Port of vscode-main/.../chat/common/requestParser/chatRequestParser.ts:

  agentReg    = /^@([\\w_\-\.]+)(?=(\s|$|\b))/i
  variableReg = /^#([\\w_\-]+)(:\d+)?(?=(\s|$|\b))/i
  slashReg    = /^\/([\p{L}\d_\-\.:]+)(?=(\s|$|\b))/iu

Scans left-to-right and produces parts. The @agent part must be the
FIRST part and only one is allowed; `/command` directly after an agent
is that agent's subcommand; a standalone `/command` is a global slash
command; `#tool`/`#file` are dynamic variables.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

AGENT_RE = re.compile(r"^@([\w_\-.]+)(?=(\s|$|\b))", re.IGNORECASE)
VARIABLE_RE = re.compile(r"^#([\w_\-]+)(:\d+)?(?=(\s|$|\b))", re.IGNORECASE)
SLASH_RE = re.compile(r"^/([^\s/]+)(?=(\s|$))", re.IGNORECASE)


@dataclass
class RequestPart:
    kind: str = "text"          # text | agent | subcommand | slashCommand
                                # | variable | tool
    value: str = ""
    prompt_text: str = ""       # the part's contribution to the prompt


@dataclass
class ParsedChatRequest:
    """Port of IParsedChatRequest."""
    parts: list = field(default_factory=list)
    text: str = ""              # the raw message

    @property
    def agent_part(self) -> Optional[RequestPart]:
        for part in self.parts:
            if part.kind == "agent":
                return part
        return None

    @property
    def subcommand_part(self) -> Optional[RequestPart]:
        for part in self.parts:
            if part.kind == "subcommand":
                return part
        return None

    @property
    def slash_command_part(self) -> Optional[RequestPart]:
        for part in self.parts:
            if part.kind == "slashCommand":
                return part
        return None

    def variable_parts(self) -> list:
        return [p for p in self.parts if p.kind == "variable"]

    def tool_parts(self) -> list:
        return [p for p in self.parts if p.kind == "tool"]


def get_prompt_text(parsed: ParsedChatRequest) -> tuple[str, dict]:
    """Port of getPromptText: join promptText contributions.

    Agent/subcommand parts contribute empty strings (the prefix is
    stripped). Returns (message, diff) where diff maps part ids to
    their lengths so variable ranges can be re-based.
    """
    message = "".join(part.prompt_text for part in parsed.parts)
    diff = {id(part): len(part.prompt_text) for part in parsed.parts}
    return message, diff


def parse_chat_request(message: str, *,
                       selected_agent: Optional[str] = None,
                       known_agents: Optional[set] = None,
                       known_commands: Optional[set] = None,
                       ) -> ParsedChatRequest:
    """Tokenize @agent /command #variable out of the raw prompt.

    Port of ChatRequestParser.parseChatRequest (simplified: no
    location/attachment-capability context).
    """
    parsed = ParsedChatRequest(text=message)
    remaining = message
    seen_agent = False
    known_agents = known_agents or set()
    known_commands = known_commands or set()

    while remaining:
        # ── @agent (must be first) ──────────────────────────────────
        if not seen_agent and not parsed.parts:
            m = AGENT_RE.match(remaining)
            if m and (not known_agents or m.group(1).lower()
                      in {a.lower() for a in known_agents}):
                parsed.parts.append(RequestPart(kind="agent",
                                                value=m.group(1)))
                seen_agent = True
                remaining = remaining[m.end():].lstrip()
                continue

        # ── /command (agent subcommand or standalone slash) ─────────
        m = SLASH_RE.match(remaining)
        if m:
            command = m.group(1)
            if seen_agent and not any(
                    p.kind in ("subcommand", "slashCommand")
                    for p in parsed.parts):
                parsed.parts.append(RequestPart(kind="subcommand",
                                                value=command))
            elif not known_commands or command in known_commands:
                parsed.parts.append(RequestPart(kind="slashCommand",
                                                value=command))
            else:
                # Unknown command: leave as literal text
                break
            remaining = remaining[m.end():].lstrip()
            continue

        # ── #variable / #tool ───────────────────────────────────────
        m = VARIABLE_RE.match(remaining)
        if m:
            kind = "tool" if _is_tool_variable(m.group(1)) else "variable"
            parsed.parts.append(RequestPart(kind=kind, value=m.group(1)))
            remaining = remaining[m.end():].lstrip()
            continue

        # ── Plain text: consume to the end ──────────────────────────
        parsed.parts.append(RequestPart(kind="text",
                                        value=remaining.strip(),
                                        prompt_text=remaining.strip()))
        break

    if selected_agent and not seen_agent:
        parsed.parts.insert(0, RequestPart(kind="agent",
                                           value=selected_agent))
    return parsed


_TOOL_NAMES = {"tool", "tools", "toolset"}


def _is_tool_variable(name: str) -> bool:
    return name.lower() in _TOOL_NAMES


def strip_agent_prefix(parsed: ParsedChatRequest) -> str:
    """The model-visible prompt with @agent and /command prefixes removed."""
    message, _ = get_prompt_text(parsed)
    return message.strip()
