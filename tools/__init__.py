# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
# Tools package — IPP v0.2.3 public surface
#
#   • Flat legacy tool functions → re-exported from tools.codex
#   • Registry access functions   → merged into tools/ipp_executor.py
#   • IPP executor surface        → tools/ipp_executor.py
from tools.codex import (
    TOOLS, TOOL_MAP, execute_tool,
    tool_shell_command, tool_read_file, tool_write_file, tool_list_directory,
    tool_search_files, tool_grep_search, tool_apply_patch, tool_view_image,
    tool_current_time, tool_plan, tool_request_user_input,
    tool_spawn_agent, tool_wait_agent, tool_list_agents, tool_cancel_agent,
    tool_send_notification, tool_memory_read, tool_memory_write, tool_web_search,
    get_plans, get_sub_agents, get_pending_questions,
)

from tools.ipp_executor import (
    get_tool_registry, reset_tool_registry, get_validator, get_deferral_service,
    get_engine_tools, get_engine_tool_defs, get_engine_tool_count,
    list_engine_toolsets, list_all_tools, get_tool_catalog,
    get_tool_openai_defs,
    # IPP v0.2.2
    ipp_definition, ipp_executor, execute_ipp, register_ipp,
)

__all__ = [
    "TOOLS", "TOOL_MAP", "execute_tool", "tool_shell_command",
    "tool_read_file", "tool_write_file", "tool_list_directory",
    "tool_search_files", "tool_grep_search", "tool_apply_patch",
    "tool_view_image", "tool_current_time", "tool_plan",
    "tool_request_user_input", "tool_spawn_agent", "tool_wait_agent",
    "tool_list_agents", "tool_cancel_agent", "tool_send_notification",
    "tool_memory_read", "tool_memory_write", "tool_web_search",
    "get_plans", "get_sub_agents", "get_pending_questions",
    "get_tool_registry", "reset_tool_registry", "get_validator",
    "get_deferral_service", "get_engine_tools", "get_engine_tool_defs",
    "get_engine_tool_count", "list_engine_toolsets", "list_all_tools",
    "get_tool_catalog", "get_tool_openai_defs",
    "ipp_definition", "ipp_executor", "execute_ipp", "register_ipp",
]
