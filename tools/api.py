"""
tools/api.py — MCP (Model Context Protocol) — IPP Decentralized Tool Dispatch

IPP Architecture:
  Every tool is an IPP (Information Processing Protocol).
  This is THE single MCP dispatch layer — all engines use this to discover,
  filter, and call tools. No hardcoded tool lists. No double-registration.

  Key functions:
    • get_tool_registry()       — THE single registry (singleton)
    • get_engine_tools(id)       — tools filtered for a specific engine by preset
    • get_engine_tool_defs(id)   — OpenAI-format definitions for LLM
    • execute_tool(name, args)   — IPP tool dispatch

  Registration happens ONCE in tools/copilot/register.py:register_all_tools(),
  which covers Copilot + Codex + Grok. Claude tools are added by the
  Claude register module. No tool is ever registered twice.

  Protocol stack:
    MCP (this)     — Model Context Protocol (tool dispatch)
    ACP (agents/)  — Agent Communication Protocol (engine dispatch)
    KGP (kg/)      — Knowledge Graph Protocol
    RP  (ref/)     — Reference Protocol
"""

from __future__ import annotations
from typing import Any

# ── Backward-compatible flat Codex tools (19 function-based tools) ──────
from tools.codex import (
    TOOLS, TOOL_MAP, execute_tool,
    tool_shell_command, tool_read_file, tool_write_file,
    tool_list_directory, tool_search_files, tool_grep_search,
    tool_apply_patch, tool_view_image, tool_current_time,
    tool_plan, tool_request_user_input,
    tool_spawn_agent, tool_wait_agent, tool_list_agents, tool_cancel_agent,
    tool_send_notification, tool_memory_read, tool_memory_write,
    tool_web_search,
    get_plans, get_sub_agents, get_pending_questions,
)


# ══════════════════════════════════════════════════════════════════════════════
# Unified Tool Registry (singleton, lazy-init)
# ══════════════════════════════════════════════════════════════════════════════

_REGISTRY_INIT = False


def _ensure_registry():
    """Lazy-initialize the tool registry. Called once, does not re-register."""
    global _REGISTRY_INIT
    if not _REGISTRY_INIT:
        # Copilot + Codex + Grok — all registered in one call
        from tools.copilot.register import register_all_tools
        register_all_tools()
        # Claude-specific tools (memory management, permission management)
        try:
            from tools.claude.register import register_all_claude_tools
            register_all_claude_tools()
        except ImportError:
            pass
        _REGISTRY_INIT = True


def get_tool_registry():
    """Get the singleton ToolRegistry."""
    _ensure_registry()
    from tools.copilot.tool_registry import get_tool_registry as _gtr
    return _gtr()


def reset_tool_registry():
    """Reset the registry (for testing)."""
    global _REGISTRY_INIT
    _REGISTRY_INIT = False
    from tools.copilot.tool_registry import get_tool_registry as _gtr
    reg = _gtr()
    reg.clear()
    return reg


# ══════════════════════════════════════════════════════════════════════════════
# Per-Engine Tool Catalog — the IPP bridge between ACP and MCP
# ══════════════════════════════════════════════════════════════════════════════

_ENGINE_PRESETS: dict[str, dict] = {}


def _load_engine_presets():
    """Lazily load toolset presets from each engine's definition module."""
    global _ENGINE_PRESETS
    if _ENGINE_PRESETS:
        return

    # Codex: flat tools
    try:
        _ENGINE_PRESETS["codex"] = {
            "all": [t["function"]["name"] for t in TOOLS],
        }
    except Exception:
        pass

    # Grok: 9 toolset presets
    try:
        from agents.grok.definition import TOOLSET_PRESETS
        _ENGINE_PRESETS["grok"] = dict(TOOLSET_PRESETS)
    except ImportError:
        pass

    # Claude: 8 toolset presets
    try:
        from agents.claude.definition import CLAUDE_TOOLSET_PRESETS
        _ENGINE_PRESETS["claude"] = dict(CLAUDE_TOOLSET_PRESETS)
    except ImportError:
        pass


def get_engine_tools(engine_id: str, preset: str = "") -> list[str]:
    """Get tool names available to a specific engine+preset.

    IPP bridge: agents/ (ACP) queries tools/ (MCP) for their toolset.

    Args:
        engine_id: 'copilot', 'codex', 'grok', 'claude'
        preset: preset name (claude-full, grok-build, etc). Empty = engine default.

    Returns:
        List of registered tool name strings.
    """
    _load_engine_presets()

    # Try engine-specific preset
    if engine_id in _ENGINE_PRESETS:
        engine_presets = _ENGINE_PRESETS[engine_id]
        # Resolve preset: explicit > engine default > first preset > all tools
        if preset and preset in engine_presets:
            return engine_presets[preset]
        # Try engine default from ENGINE_DEFAULTS
        from agents.api import ENGINE_DEFAULTS
        default_preset = ENGINE_DEFAULTS.get(engine_id, {}).get("preset", "")
        if default_preset and default_preset in engine_presets:
            return engine_presets[default_preset]
        # Fall back to first available preset
        if engine_presets:
            return list(engine_presets.values())[0]

    # Default: all registered tools
    _ensure_registry()
    return get_tool_registry().list_names()


def get_engine_tool_defs(engine_id: str, preset: str = "", model_id: str = "") -> list[dict]:
    """Get OpenAI-format tool definitions for a specific engine+preset.

    Returns filtered list of {"type":"function","function":{...}} dicts.
    """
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


# ══════════════════════════════════════════════════════════════════════════════
# Tool Catalog (flat, for UI display)
# ══════════════════════════════════════════════════════════════════════════════

def _category_for(name: str) -> str:
    m = name.lower()
    if any(kw in m for kw in ("read_file","list_directory","list_dir","view_image","current_time","get_errors","get_notebook")): return "read"
    if any(kw in m for kw in ("grep","search_files","github","search_workspace","find_text","find_files")): return "search"
    if any(kw in m for kw in ("write_file","create_file","create_directory","replace_string","multi_replace","apply_patch","edit_notebook","edit_file")): return "edit"
    if any(kw in m for kw in ("shell_command","run_in_terminal","run_notebook","kill_terminal","create_and_run_task","get_task_output")): return "execute"
    if any(kw in m for kw in ("plan","manage_todo","task_complete","request_user","enter_plan","exit_plan","get_plan_status","get_goal")): return "plan"
    if any(kw in m for kw in ("spawn_agent","wait_agent","list_agents","cancel_agent","search_subagent","explore_subagent","switch_agent")): return "sub_agent"
    if any(kw in m for kw in ("memory_read","memory_write","resolve_memory","claude_memory")): return "memory"
    if any(kw in m for kw in ("web_search","web_fetch","fetch_webpage","fetch_web")): return "web"
    if any(kw in m for kw in ("scheduler")): return "scheduler"
    if any(kw in m for kw in ("ask_user","update_goal","ask_question")): return "interaction"
    if any(kw in m for kw in ("claude_grant","claude_revoke","claude_list_permission")): return "permission"
    if any(kw in m for kw in ("notification","install_extension","run_vscode","get_vscode","create_new_workspace","tool_search","session_store")): return "utility"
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

__all__ = [
    # Backward-compatible flat API
    "TOOLS", "TOOL_MAP", "execute_tool",
    "tool_shell_command", "tool_read_file", "tool_write_file",
    "tool_list_directory", "tool_search_files", "tool_grep_search",
    "tool_apply_patch", "tool_view_image", "tool_current_time",
    "tool_plan", "tool_request_user_input",
    "tool_spawn_agent", "tool_wait_agent", "tool_list_agents", "tool_cancel_agent",
    "tool_send_notification", "tool_memory_read", "tool_memory_write", "tool_web_search",
    "get_plans", "get_sub_agents", "get_pending_questions",
    # Registry
    "get_tool_registry", "reset_tool_registry", "get_validator", "get_deferral_service",
    # IPP per-engine catalog
    "get_engine_tools", "get_engine_tool_defs", "get_engine_tool_count",
    "list_engine_toolsets",
    # Flat catalog
    "list_all_tools", "get_tool_catalog", "get_tool_openai_defs",
]
