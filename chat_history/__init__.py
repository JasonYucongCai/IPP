# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
# Chat history package — IPP v0.2.3 public surface
from chat_history.ipp_executor import (
    ProjectManager, get_project_manager,
    TaskScheduler, get_task_scheduler,
    ContextManager, SessionState, WorkspaceSnapshot,
    # IPP v0.2.2 surface
    ipp_definition, ipp_executor, execute_ipp, register_ipp,
)

__all__ = [
    "ProjectManager", "get_project_manager", "TaskScheduler",
    "ContextManager", "SessionState", "WorkspaceSnapshot",
    "get_task_scheduler", "ipp_definition", "ipp_executor", "execute_ipp",
    "register_ipp",
]
