"""
chat_history API — decentralized module interface for persistence.

This is the SINGLE public entry point for the chat_history module.
All other modules should import from here, never from internal files.

Exports:
  • ProjectManager       — CRUD for projects and tasks, persisted to disk
  • get_project_manager   — Singleton accessor
  • TaskScheduler         — Background scheduler (interval/hourly/daily/weekly/once)
  • ContextManager        — Token counting, compaction, workspace snapshots
  • SessionState          — Persistent session state
"""

from chat_history.projects import ProjectManager, get_project_manager
from chat_history.scheduler import TaskScheduler
from chat_history.context_manager import ContextManager, SessionState, WorkspaceSnapshot

__all__ = ["ProjectManager", "get_project_manager", "TaskScheduler"]
