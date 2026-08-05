# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
Codex Local — Project & Task Manager

Manages named project folders and tracked tasks within them.
Stores state in chat_history/.codex/projects.json
Each project gets its own directory under chat_history/projects/
"""

import json
import os
import uuid
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional
from config import Config

# ── Chat history root directory (where this module lives) ────────────────
_CHAT_HISTORY_DIR = Path(__file__).resolve().parent

# Singleton instance
_project_manager: Optional["ProjectManager"] = None


def get_project_manager() -> "ProjectManager":
    """Get or create the singleton ProjectManager instance."""
    global _project_manager
    if _project_manager is None:
        _project_manager = ProjectManager()
    return _project_manager


class ProjectManager:
    """Manages projects and their tasks, persisted to disk."""

    def __init__(self):
        self._state_dir = _CHAT_HISTORY_DIR / ".codex"
        self._state_file = self._state_dir / "projects.json"
        self._projects_dir = _CHAT_HISTORY_DIR / "projects"
        self._state_dir.mkdir(parents=True, exist_ok=True)
        self._projects_dir.mkdir(parents=True, exist_ok=True)
        self._load()

    # ════════════════════════════════════════════════════════════════════════
    # Persistence
    # ════════════════════════════════════════════════════════════════════════

    def _load(self):
        """Load state from disk or initialize empty."""
        if self._state_file.exists():
            try:
                self._data = json.loads(self._state_file.read_text(encoding="utf-8"))
                if "projects" not in self._data:
                    self._data = {"projects": {}, "active_project": None, "global_tasks": {}}
            except Exception:
                self._data = {"projects": {}, "active_project": None, "global_tasks": {}}
        else:
            self._data = {"projects": {}, "active_project": None, "global_tasks": {}}
            self._save()

    def _save(self):
        """Persist state to disk."""
        self._state_file.parent.mkdir(parents=True, exist_ok=True)
        self._state_file.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8")

    # ════════════════════════════════════════════════════════════════════════
    # Projects
    # ════════════════════════════════════════════════════════════════════════

    def create_project(self, name: str, description: str = "") -> dict:
        """Create a new project with its own directory and return it."""
        pid = str(uuid.uuid4())[:8]
        slug = name.lower().replace(" ", "_").replace("/", "_")[:40]
        proj_dir = self._projects_dir / slug
        proj_dir.mkdir(parents=True, exist_ok=True)

        now = datetime.now(timezone.utc).isoformat()
        project = {
            "id": pid,
            "name": name,
            "slug": slug,
            "description": description,
            "directory": str(proj_dir),
            "created_at": now,
            "updated_at": now,
            "tasks": {},
        }
        self._data["projects"][pid] = project
        if self._data["active_project"] is None:
            self._data["active_project"] = pid
        self._save()
        return self._to_api(project)

    def get_project(self, pid: str) -> Optional[dict]:
        """Get a single project by ID."""
        p = self._data["projects"].get(pid)
        return self._to_api(p) if p else None

    def list_projects(self) -> list:
        """Return all projects as API-ready dicts."""
        return [self._to_api(p) for p in self._data["projects"].values()]

    def delete_project(self, pid: str) -> bool:
        """Delete a project (keeps the directory, just removes tracking)."""
        if pid not in self._data["projects"]:
            return False
        del self._data["projects"][pid]
        if self._data["active_project"] == pid:
            remaining = list(self._data["projects"].keys())
            self._data["active_project"] = remaining[0] if remaining else None
        self._save()
        return True

    def set_active_project(self, pid: str) -> bool:
        """Switch the active/visible project."""
        if pid and pid not in self._data["projects"]:
            return False
        self._data["active_project"] = pid
        self._save()
        return True

    def get_active_project(self) -> Optional[str]:
        """Get the currently active project ID."""
        return self._data.get("active_project")

    # ════════════════════════════════════════════════════════════════════════
    # Tasks
    # ════════════════════════════════════════════════════════════════════════

    def create_task(self, project_id: str, title: str, description: str = "",
                    priority: str = "medium", assignee: str = "codex") -> dict:
        """Create a new task in a project."""
        proj = self._data["projects"].get(project_id)
        if not proj:
            return {"error": f"Project {project_id} not found"}

        tid = str(uuid.uuid4())[:8]
        now = datetime.now(timezone.utc).isoformat()
        task = {
            "id": tid,
            "title": title,
            "description": description,
            "status": "pending",
            "priority": priority,
            "assignee": assignee,
            "created_at": now,
            "updated_at": now,
            "completed_at": None,
        }
        proj["tasks"][tid] = task
        proj["updated_at"] = now
        self._save()
        return task

    def update_task(self, project_id: str, task_id: str, updates: dict) -> Optional[dict]:
        """Update task fields."""
        proj = self._data["projects"].get(project_id)
        if not proj:
            return None
        task = proj["tasks"].get(task_id)
        if not task:
            return None

        allowed = {"title", "description", "status", "priority", "assignee"}
        for key, val in updates.items():
            if key in allowed:
                task[key] = val

        task["updated_at"] = datetime.now(timezone.utc).isoformat()
        if updates.get("status") == "completed" and task["completed_at"] is None:
            task["completed_at"] = datetime.now(timezone.utc).isoformat()
        elif updates.get("status") != "completed":
            task["completed_at"] = None

        proj["updated_at"] = task["updated_at"]
        self._save()
        return task

    def delete_task(self, project_id: str, task_id: str) -> bool:
        """Delete a task from a project."""
        proj = self._data["projects"].get(project_id)
        if not proj or task_id not in proj["tasks"]:
            return False
        del proj["tasks"][task_id]
        proj["updated_at"] = datetime.now(timezone.utc).isoformat()
        self._save()
        return True

    def list_tasks(self, project_id: str = None) -> list:
        """List tasks for a project (or all active project tasks)."""
        pid = project_id or self._data.get("active_project")
        if not pid or pid not in self._data["projects"]:
            return []

        proj = self._data["projects"][pid]
        return [t for t in proj["tasks"].values() if t["status"] != "archived"]

    # ════════════════════════════════════════════════════════════════════════
    # Global Tasks (project-independent)
    # ════════════════════════════════════════════════════════════════════════

    def create_global_task(self, title: str, description: str = "", priority: str = "medium") -> dict:
        """Create a standalone task not tied to any project."""
        tid = str(uuid.uuid4())[:8]
        now = datetime.now(timezone.utc).isoformat()
        task = {
            "id": tid, "title": title, "description": description,
            "status": "pending", "priority": priority, "assignee": "codex",
            "created_at": now, "updated_at": now, "completed_at": None,
        }
        if "global_tasks" not in self._data:
            self._data["global_tasks"] = {}
        self._data["global_tasks"][tid] = task
        self._save()
        return task

    def update_global_task(self, task_id: str, updates: dict) -> Optional[dict]:
        """Update a global task."""
        task = self._data.get("global_tasks", {}).get(task_id)
        if not task:
            return None
        allowed = {"title", "description", "status", "priority", "assignee"}
        for key, val in updates.items():
            if key in allowed:
                task[key] = val
        task["updated_at"] = datetime.now(timezone.utc).isoformat()
        if updates.get("status") == "completed":
            task["completed_at"] = task.get("completed_at") or datetime.now(timezone.utc).isoformat()
        elif updates.get("status") is not None and updates["status"] != "completed":
            task["completed_at"] = None
        self._save()
        return task

    def delete_global_task(self, task_id: str) -> bool:
        """Delete a global task."""
        if task_id not in self._data.get("global_tasks", {}):
            return False
        del self._data["global_tasks"][task_id]
        self._save()
        return True

    def list_global_tasks(self) -> list:
        """List all global tasks."""
        return [t for t in self._data.get("global_tasks", {}).values() if t.get("status") != "archived"]

    def get_summary(self) -> dict:
        """Return a summary of all projects, global tasks, and the active one."""
        projects = self.list_projects()
        global_tasks = self.list_global_tasks()
        active_id = self._data.get("active_project")
        active = self.get_project(active_id) if active_id else None
        total_tasks = sum(p.get("task_count", 0) for p in projects) + len(global_tasks)
        total_done = sum(p.get("tasks_done", 0) for p in projects) + sum(1 for t in global_tasks if t["status"] == "completed")
        return {
            "projects": projects,
            "active_project": active,
            "global_tasks": global_tasks,
            "total_projects": len(projects),
            "total_tasks": total_tasks,
            "total_done": total_done,
        }

    # ════════════════════════════════════════════════════════════════════════
    # Helpers
    # ════════════════════════════════════════════════════════════════════════

    def _to_api(self, project: dict) -> dict:
        """Convert internal project dict to API-safe format."""
        tasks = [t for t in project.get("tasks", {}).values() if t.get("status") != "archived"]
        done = sum(1 for t in tasks if t["status"] == "completed")
        return {
            "id": project["id"],
            "name": project["name"],
            "slug": project["slug"],
            "description": project.get("description", ""),
            "directory": project.get("directory", ""),
            "created_at": project.get("created_at", ""),
            "updated_at": project.get("updated_at", ""),
            "task_count": len(tasks),
            "tasks_done": done,
            "tasks": tasks,
        }
