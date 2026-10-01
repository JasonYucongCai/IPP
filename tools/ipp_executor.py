# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.

# ═══════════════════════════════════════════════════════════════════════════
# IPP v0.2.8 — THIS FILE REALIZES Ξ (the Executor) + H OF ONE NODE
# ═══════════════════════════════════════════════════════════════════════════
# Pipeline:  F (this folder's ipp.json) × 𝒢 ──► Γ (ipp/constructor.py)
#            ──► (Ω_k, Ξ_k) per channel — this module owns the Ξ side
#            AND the handler H that the Object binds.
#
# This is the folder's PUBLIC IPP SURFACE — the uniform 5-function
# contract every folder exposes (the platform's decentralized entry
# points, spec §7.3):
#     ipp_definition()  → F (the folder's IPP Json File)
#     get_ipp_executor()/ipp_executor() → the constructed Ξ (guardrail
#         envelope: ι_pre → π → [Ω.run] → ι_post → ρ → τ*_dispatch)
#     execute_ipp(payload) → guarded execution through that envelope
#     register_ipp()    → register this node in the decentralized
#         registry (graph context 𝒢, §3.2)
#
# The Executor owns the ENFORCEMENT layers of the ten-layer taxonomy
# (spec §7.1, Theorem 3): Λ5 Integrity (ξ_decl.integrity), Λ7 Policy,
# Λ8 Provenance, Λ9 Error, Λ10 Edge/Topology (external K_τ + internal
# topology). The COMPUTATION layers (Λ1–Λ4, Λ6) live in the sibling
# ipp_object.py.
#
# The handler H defined here (`_handler`) is the node's core
# transformation — a pure routing function (routers), a real engine
# driver (agents.*), a provider driver (llms.*), etc. It runs INSIDE
# the envelope only (Invariant I2 — no bypass).
# ═══════════════════════════════════════════════════════════════════════════
"""
tools/ipp_executor.py — MCP (Model Context Protocol) IPP v0.2.8 Router
                  + public surface (tools.mcp)

This module IS the single public surface of the tools folder. It
provides:

  1. The tools.mcp ROUTER node (Ξ) — routes every tool operation to the
     four real toolset IPP nodes (ownership-based):

        tools.copilot ── full registry toolset (real execution, scoped)
        tools.codex   ── 19 legacy flat tools  (real execution, scoped)
        tools.grok    ── grok-build toolset    (real execution, scoped)
        tools.claude  ── claude-full toolset   (real execution, scoped)

     Ownership priority: claude-specific → codex legacy → grok toolset →
     copilot (default). Each routed hop is guarded and audited.

  2. The tool-registry access functions (get_tool_registry,
     reset_tool_registry, get_engine_tools, get_engine_tool_defs,
     get_engine_tool_count, list_engine_toolsets, list_all_tools,
     get_tool_catalog, get_tool_openai_defs, get_validator,
     get_deferral_service).

The flat legacy tool functions (TOOLS, TOOL_MAP, execute_tool, ...)
are re-exported by the tools package from tools.codex directly.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from ipp.api import (ExecutionContext, ExecutionResult, IPPDefinition,
                     IPPExecutor, get_registry)
from ipp.schema import load_definition_file

logger = logging.getLogger("tools.ipp")

NODE_ID = "tools.mcp"
_JSON_PATH = Path(__file__).resolve().parent / "ipp.json"

# Engine id → toolset node (for tool_defs routing)
ENGINE_TOOLSET_NODES = {
    "copilot": "tools.copilot",
    "codex": "tools.codex",
    "grok": "tools.grok",
    "claude": "tools.claude",
}

_OWNERSHIP_CACHE: Optional[dict[str, str]] = None
_ENGINE_PRESETS: dict[str, dict[str, list[str]]] = {}


# ══════════════════════════════════════════════════════════════════════════════
# Tool-registry access functions
# ══════════════════════════════════════════════════════════════════════════════

def _ensure_registry():
    """Ensure the global ToolRegistry is populated (idempotent).

    Tool registration is an import side-effect across the toolsets;
    the full chain (copilot + codex fallbacks + grok + claude) runs
    every time — each register_all_* call is individually idempotent.
    """
    try:
        from tools.copilot.register import register_all_tools
        register_all_tools()
    except Exception as e:  # pragma: no cover
        logger.warning("copilot toolset registration failed: %s", e)
    try:
        from tools.claude.register import register_all_claude_tools
        register_all_claude_tools()
    except Exception as e:  # pragma: no cover
        logger.warning("claude toolset registration failed: %s", e)
    try:
        from tools.grok.register import register_all_grok_tools
        register_all_grok_tools()
    except Exception as e:  # pragma: no cover
        logger.warning("grok toolset registration failed: %s", e)
    from tools.copilot.tool_registry import get_tool_registry
    return get_tool_registry()


def get_tool_registry():
    """The global ToolRegistry (copilot toolset owns it)."""
    _ensure_registry()
    from tools.copilot.tool_registry import get_tool_registry as _gtr
    return _gtr()


def reset_tool_registry():
    """Clear and re-initialize the global ToolRegistry."""
    from tools.copilot.tool_registry import reset_tool_registry as _rtr
    _rtr()
    global _OWNERSHIP_CACHE, _ENGINE_PRESETS
    _OWNERSHIP_CACHE = None
    _ENGINE_PRESETS.clear()


def _load_engine_presets() -> None:
    """Build preset → tool-name lists per engine from the toolsets."""
    if _ENGINE_PRESETS:
        return
    _ensure_registry()
    reg = get_tool_registry()
    names = sorted(reg.list_names())
    ownership = _ownership()
    legacy = sorted(n for n, o in ownership.items() if o == "tools.codex")
    grok_owned = {n for n, o in ownership.items() if o == "tools.grok"}
    claude_owned = {n for n, o in ownership.items() if o == "tools.claude"}
    # claude-full: everything except the grok-owned toolset (scoped)
    _ENGINE_PRESETS["claude"] = {
        "claude-full": sorted((set(names) | set(legacy)) - grok_owned)}
    # grok-build: everything except the claude-specific toolset (scoped)
    _ENGINE_PRESETS["grok"] = {
        "grok-build": sorted((set(names) | set(legacy)) - set(claude_owned))}
    _ENGINE_PRESETS["codex"] = {"legacy": legacy}
    _ENGINE_PRESETS["copilot"] = {"all": names}


def get_engine_tools(engine_id: str, preset: str = "") -> list[str]:
    """Get tool names available to a specific engine+preset.

    IPP bridge: agents/ (ACP) queries tools/ (MCP) for their toolset.
    """
    _load_engine_presets()
    if engine_id in _ENGINE_PRESETS:
        engine_presets = _ENGINE_PRESETS[engine_id]
        if preset and preset in engine_presets:
            return engine_presets[preset]
        from agents.ipp_executor import ENGINE_DEFAULTS
        default_preset = ENGINE_DEFAULTS.get(engine_id, {}).get("preset", "")
        if default_preset and default_preset in engine_presets:
            return engine_presets[default_preset]
        if engine_presets:
            return list(engine_presets.values())[0]
    _ensure_registry()
    return get_tool_registry().list_names()


def get_engine_tool_defs(engine_id: str, preset: str = "",
                         model_id: str = "") -> list[dict]:
    """Get OpenAI-format tool definitions for a specific engine+preset."""
    tool_names = set(get_engine_tools(engine_id, preset))
    if not tool_names:
        return []
    _ensure_registry()
    reg = get_tool_registry()
    all_defs = reg.get_all_definitions(model_id)
    return [d for d in all_defs
            if d.get("function", {}).get("name", "") in tool_names]


def get_engine_tool_count(engine_id: str, preset: str = "") -> int:
    """Count tools available to a specific engine+preset."""
    return len(get_engine_tool_defs(engine_id, preset))


def list_engine_toolsets(engine_id: str) -> list[str]:
    """List available toolset presets for an engine."""
    _load_engine_presets()
    if engine_id in _ENGINE_PRESETS:
        return list(_ENGINE_PRESETS[engine_id].keys())
    return ["all"]


def _category_for(name: str) -> str:
    m = name.lower()
    if any(kw in m for kw in ("read_file", "list_directory", "list_dir",
                              "view_image", "current_time", "get_errors",
                              "get_notebook")): return "read"
    if any(kw in m for kw in ("grep", "search_files", "github",
                              "search_workspace", "find_text",
                              "find_files")): return "search"
    if any(kw in m for kw in ("write_file", "create_file", "create_directory",
                              "replace_string", "multi_replace", "apply_patch",
                              "edit_notebook", "edit_file")): return "edit"
    if any(kw in m for kw in ("shell_command", "run_in_terminal",
                              "run_notebook", "kill_terminal",
                              "create_and_run_task",
                              "get_task_output")): return "execute"
    if any(kw in m for kw in ("plan", "manage_todo", "task_complete",
                              "request_user", "enter_plan", "exit_plan",
                              "get_plan_status", "get_goal")): return "plan"
    if any(kw in m for kw in ("spawn_agent", "wait_agent", "list_agents",
                              "cancel_agent", "search_subagent",
                              "explore_subagent", "switch_agent")): return "sub_agent"
    if any(kw in m for kw in ("memory_read", "memory_write",
                              "resolve_memory", "claude_memory")): return "memory"
    if any(kw in m for kw in ("web_search", "web_fetch", "fetch_webpage",
                              "fetch_web")): return "web"
    if any(kw in m for kw in ("scheduler")): return "scheduler"
    if any(kw in m for kw in ("ask_user", "update_goal",
                              "ask_question")): return "interaction"
    if any(kw in m for kw in ("claude_grant", "claude_revoke",
                              "claude_list_permission")): return "permission"
    if any(kw in m for kw in ("notification", "install_extension",
                              "run_vscode", "get_vscode",
                              "create_new_workspace", "tool_search",
                              "session_store")): return "utility"
    return "other"


def list_all_tools() -> list[dict]:
    _ensure_registry()
    reg = get_tool_registry()
    tools = []
    for t in reg.get_summary().get("tools", []):
        name = t["name"]
        tools.append({
            "name": name,
            "display": t.get("display", name.replace("_", " ").title()),
            "description": "",
            "category": _category_for(name),
            "deferred": t.get("deferred", False),
        })
    return sorted(tools, key=lambda x: (x["category"], x["name"]))


def get_tool_catalog() -> dict:
    tools = list_all_tools()
    groups: dict = {}
    for t in tools:
        groups.setdefault(t["category"], []).append(t)
    return {
        "total": len(tools),
        "by_category": {k: len(v) for k, v in sorted(groups.items())},
        "groups": {k: v for k, v in sorted(groups.items())},
    }


def get_tool_openai_defs(model_id: str = "") -> list[dict]:
    _ensure_registry()
    return get_tool_registry().get_all_definitions(model_id)


def get_validator():
    _ensure_registry()
    from tools.copilot.tool_validation import get_validator as _gv
    return _gv()


def get_deferral_service():
    _ensure_registry()
    from tools.copilot.tool_deferral import get_deferral_service as _gds
    return _gds()


# ══════════════════════════════════════════════════════════════════════════════
# Ownership routing (tools.mcp router)
# ══════════════════════════════════════════════════════════════════════════════

def _ownership() -> dict[str, str]:
    """tool_name → owning toolset node.

    Priority: claude-specific → codex legacy → grok toolset →
    copilot (default).
    """
    global _OWNERSHIP_CACHE
    if _OWNERSHIP_CACHE is not None:
        return _OWNERSHIP_CACHE
    _ensure_registry()
    reg = get_tool_registry()
    names = set(reg.list_names())
    from tools.codex import TOOL_MAP
    legacy = set(TOOL_MAP.keys())
    # Grok-specific toolset names (grok/register + media/web/lsp +
    # grok-build architecture tools)
    grok_names = {
        "enter_plan_mode", "exit_plan_mode", "get_plan_status",
        "ask_user_question", "update_goal", "get_goal_status",
        "scheduler_create", "scheduler_delete", "scheduler_list",
        "monitor_start", "monitor_check", "monitor_stop",
        "image_gen", "image_edit", "video_gen", "deploy_app",
        "web_fetch", "lsp",
        "memory_search", "memory_get", "send_subagent_message",
        "workflow", "search_tool", "use_tool",
    }
    # Claude-native tool names (claude-code CLI names)
    claude_native_names = {
        "TodoWrite", "Task", "BashOutput", "KillShell", "KillTask",
        "AgentOutput", "AskUserQuestion", "NotebookEdit", "WebFetch",
        "WebSearch",
    }
    ownership: dict[str, str] = {}
    for n in names:
        if n.startswith("claude_"):
            ownership[n] = "tools.claude"
        elif n in claude_native_names:
            ownership[n] = "tools.claude"
        elif n in legacy:
            ownership[n] = "tools.codex"
        elif n in grok_names:
            ownership[n] = "tools.grok"
        else:
            ownership[n] = "tools.copilot"
    for n in legacy:
        ownership.setdefault(n, "tools.codex")
    for n in claude_native_names:
        ownership.setdefault(n, "tools.claude")
    _OWNERSHIP_CACHE = ownership
    return ownership


def _route(node: str, payload: dict[str, Any],
           context: Optional[ExecutionContext]) -> Any:
    """Route a tool operation to the toolset IPP executor node."""
    result = get_registry().execute(node, payload, context)
    return result.output


# ══════════════════════════════════════════════════════════════════════════════
# Handler — the MCP router process realization (H of tools.mcp)
# ══════════════════════════════════════════════════════════════════════════════

def _handler(payload: dict[str, Any], context: ExecutionContext) -> Any:
    """Dispatch an MCP operation — routing to the toolset nodes."""
    operation = (payload or {}).get("operation", "")
    data = (payload or {}).get("data", {}) or {}

    if operation in ("list_entries", "read_text", "write_text"):
        from tools.codex.ipp_executor import register_ipp as register_codex
        register_codex()
        return _route("tools.codex", payload, context)

    if operation == "execute":
        name = data.get("tool_name", "")
        if not name:
            raise ValueError("execute requires 'tool_name'")
        owner = _ownership().get(name)
        if not owner:
            raise ValueError(f"tool {name!r} not owned by any toolset")
        return _route(owner, payload, context)

    if operation == "tool_defs":
        engine_id = data.get("engine_id", "")
        if engine_id in ENGINE_TOOLSET_NODES:
            return _route(ENGINE_TOOLSET_NODES[engine_id], payload, context)
        # no engine filter → unified definitions
        return {"tool_defs": get_tool_openai_defs(data.get("model_id", ""))}

    if operation == "tool_info":
        name = data.get("tool_name", "")
        owner = _ownership().get(name)
        if not owner:
            raise ValueError(f"unknown tool: {name!r}")
        return _route(owner, payload, context)

    if operation in ("list_tools", "catalog"):
        # Aggregate across the tool registry (all toolsets)
        reg = get_tool_registry()
        names = sorted(reg.list_names())
        if operation == "list_tools":
            return {"tools": [{"name": n} for n in names], "count": len(names)}
        return {"catalog": get_tool_catalog()}

    if operation == "list_engines_toolsets":
        engine_id = data.get("engine_id", "")
        if engine_id:
            return {"engine_id": engine_id,
                    "toolsets": list_engine_toolsets(engine_id)}
        return {"toolsets": {eid: list_engine_toolsets(eid)
                             for eid in ENGINE_TOOLSET_NODES}}

    if operation == "reset":
        reset_tool_registry()
        return {"reset": True}

    raise ValueError(f"unknown MCP operation: {operation!r}")


# ══════════════════════════════════════════════════════════════════════════════
# IPP v0.2.8 surface
# ══════════════════════════════════════════════════════════════════════════════

def ipp_definition() -> IPPDefinition:
    """Load the declarative IPP Json File for this folder (F)."""
    return load_definition_file(_JSON_PATH)


def get_ipp_executor() -> IPPExecutor:
    """The folder's constructed IPP Executor (Ξ) — the MCP router."""
    from tools.ipp_object import get_ipp_object
    return get_ipp_object().executor


def ipp_executor() -> IPPExecutor:
    """Register + return the tools.mcp executor (compat name)."""
    register_ipp()
    return get_ipp_executor()


def execute_ipp(payload: dict[str, Any],
                context: Optional[ExecutionContext] = None) -> ExecutionResult:
    """Execute a tool operation through the full guardrail envelope."""
    register_ipp()
    return get_registry().execute(NODE_ID, payload, context)


def register_ipp() -> str:
    """Register the tools.mcp node in the decentralized registry."""
    get_registry().register_folder(_JSON_PATH.parent)
    return NODE_ID
