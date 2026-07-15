"""tools API — UNIFIED tool interface. All 45 tools (Codex 19 + Copilot 26) in one registry.

Exports:
  • get_tool_registry()      — THE single registry for all tools
  • list_all_tools()          — all tools from the unified registry
  • get_tool_catalog()        — all tools grouped by category
  • TOOLS, TOOL_MAP, execute_tool  — backward-compatible flat API
"""
from __future__ import annotations
from typing import Any

# Backward-compatible flat Codex tools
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

# ── Unified registry (lazy) ──────────────────────────────────────────
_REGISTRY_INIT = False

def _ensure_registry():
    global _REGISTRY_INIT
    if not _REGISTRY_INIT:
        from tools.copilot.register import register_all_tools
        register_all_tools()
        _REGISTRY_INIT = True

def get_tool_registry():
    _ensure_registry()
    from tools.copilot.tool_registry import get_tool_registry as _gtr
    return _gtr()

def reset_tool_registry():
    global _REGISTRY_INIT
    _REGISTRY_INIT = False
    from tools.copilot.tool_registry import get_tool_registry as _gtr
    reg = _gtr(); reg.clear(); return reg

def get_validator():
    _ensure_registry()
    from tools.copilot.tool_validation import get_validator as _gv
    return _gv()

def get_deferral_service():
    _ensure_registry()
    from tools.copilot.tool_deferral import get_deferral_service as _gds
    return _gds()

# ── Catalog queries (from one registry) ──────────────────────────────

def _category_for(name: str) -> str:
    m = name.lower()
    if any(kw in m for kw in ("read_file","list_directory","list_dir","view_image","current_time","get_errors","get_notebook")): return "read"
    if any(kw in m for kw in ("grep","search_files","codebase","find_files","find_text","search_workspace","github_repo","github_text")): return "search"
    if any(kw in m for kw in ("write_file","create_file","create_directory","replace_string","multi_replace","apply_patch","insert_edit","edit_notebook","edit_file")): return "edit"
    if any(kw in m for kw in ("shell_command","run_in_terminal","run_notebook","execution_subagent","create_and_run_task","run_task","kill_terminal")): return "execute"
    if any(kw in m for kw in ("plan","manage_todo","task_complete","request_user")): return "plan"
    if any(kw in m for kw in ("spawn_agent","wait_agent","list_agents","cancel_agent","search_subagent","explore_subagent","switch_agent")): return "sub_agent"
    if any(kw in m for kw in ("memory")): return "memory"
    if any(kw in m for kw in ("web_search","fetch_webpage","github_repo","github_text")): return "web"
    if any(kw in m for kw in ("notification","install_extension","run_vscode","get_vscode","create_new_workspace","tool_search","session_store","skill")): return "utility"
    return "other"

def list_all_tools() -> list[dict]:
    _ensure_registry()
    reg = get_tool_registry()
    tools = []
    for t in reg.get_summary().get("tools", []):
        name = t["name"]
        tools.append({
            "name": name, "display": t.get("display", name.replace("_", " ").title()),
            "description": "", "category": _category_for(name),
            "deferred": t.get("deferred", False),
        })
    return sorted(tools, key=lambda t: (t["category"], t["name"]))

def get_tool_catalog() -> dict:
    tools = list_all_tools()
    groups: dict[str,list] = {}
    for t in tools: groups.setdefault(t["category"], []).append(t)
    return {"total": len(tools), "by_category": {k: len(v) for k, v in sorted(groups.items())}, "groups": {k: v for k, v in sorted(groups.items())}}

def get_tool_openai_defs(model_id: str = "") -> list[dict]:
    _ensure_registry()
    return get_tool_registry().get_all_definitions(model_id)

__all__ = [
    "TOOLS","TOOL_MAP","execute_tool",
    "tool_shell_command","tool_read_file","tool_write_file","tool_list_directory",
    "tool_search_files","tool_grep_search","tool_apply_patch","tool_view_image",
    "tool_current_time","tool_plan","tool_request_user_input",
    "tool_spawn_agent","tool_wait_agent","tool_list_agents","tool_cancel_agent",
    "tool_send_notification","tool_memory_read","tool_memory_write","tool_web_search",
    "get_plans","get_sub_agents","get_pending_questions",
    "get_tool_registry","reset_tool_registry","get_validator","get_deferral_service",
    "list_all_tools","get_tool_catalog","get_tool_openai_defs",
]
