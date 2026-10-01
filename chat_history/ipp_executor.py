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
chat_history/ipp_executor.py — Persistence IPP v0.2.8 Executor
                          + public surface

This module IS the single public surface of the chat_history folder.
The implementations live in chat_history/projects.py,
chat_history/scheduler.py and chat_history/context_manager.py.

  IPP Json File (chat_history/ipp.json) ──► Γ ──► this Ξ (guardrail envelope)

The handler dispatches persistence operations (projects, tasks,
scheduler, context management, session state).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from ipp.api import (ExecutionContext, ExecutionResult, IPPDefinition,
                     IPPExecutor, get_registry)
from ipp.schema import load_definition_file

from chat_history.projects import ProjectManager, get_project_manager
from chat_history.scheduler import TaskScheduler, get_task_scheduler
from chat_history.context_manager import (ContextManager, SessionState,
                                          WorkspaceSnapshot)

logger = logging.getLogger("chat_history.ipp")

NODE_ID = "chat_history.persistence"
_JSON_PATH = Path(__file__).resolve().parent / "ipp.json"


# ══════════════════════════════════════════════════════════════════════════════
# Handler — the persistence process realization (H of chat_history.persistence)
# ══════════════════════════════════════════════════════════════════════════════

def _handler(payload: dict[str, Any], context: ExecutionContext) -> Any:
    """Dispatch a persistence operation to the chat_history services."""
    operation = (payload or {}).get("operation", "")
    data = (payload or {}).get("data", {}) or {}

    if operation in ("create_conversation", "save_conversation", "get_conversation",
                     "list_conversations", "delete_conversation"):
        from chat_history.conversations import get_conversation_store
        store = get_conversation_store()
        if operation == "create_conversation":
            return {"conversation": store.create(data.get("engine_type", "copilot"))}
        if operation == "save_conversation":
            return {"conversation": store.save(data.get("conversation", {}))}
        if operation == "get_conversation":
            return {"conversation": store.load(data.get("id", ""))}
        if operation == "list_conversations":
            return {"conversations": store.list()}
        return {"deleted": store.delete(data.get("id", ""))}

    # ── Projects ────────────────────────────────────────────────────────
    if operation == "create_project":
        return {"project": get_project_manager().create_project(
            name=data.get("name", ""), description=data.get("description", ""))}

    if operation == "get_project":
        return {"project": get_project_manager().get_project(
            data.get("project_id", ""))}

    if operation == "list_projects":
        return {"projects": get_project_manager().list_projects()}

    if operation == "delete_project":
        return {"deleted": get_project_manager().delete_project(
            data.get("project_id", ""))}

    # ── Tasks ───────────────────────────────────────────────────────────
    if operation == "create_task":
        return {"task": get_project_manager().create_task(
            project_id=data.get("project_id", ""),
            title=data.get("title", ""),
            description=data.get("description", ""),
        )}

    if operation == "update_task":
        return {"task": get_project_manager().update_task(
            project_id=data.get("project_id", ""),
            task_id=data.get("task_id", ""),
            updates=data.get("updates", {}),
        )}

    if operation == "delete_task":
        return {"deleted": get_project_manager().delete_task(
            project_id=data.get("project_id", ""),
            task_id=data.get("task_id", ""),
        )}

    if operation == "list_tasks":
        return {"tasks": get_project_manager().list_tasks(
            project_id=data.get("project_id"))}

    # ── Scheduler ───────────────────────────────────────────────────────
    if operation == "scheduler_add":
        scheduler = get_task_scheduler()
        scheduler.add_task(
            name=data.get("name", ""),
            task_desc=data.get("task_desc", ""),
            schedule_type=data.get("schedule_type", "interval"),
            interval_minutes=data.get("interval_minutes", 60),
            interval_hours=data.get("interval_hours", 1),
            time_str=data.get("time_str", "09:00"),
            days=data.get("days"),
            datetime_str=data.get("datetime_str", ""),
            run_immediately=bool(data.get("run_immediately", True)),
        )
        return {"added": True, "name": data.get("name", "")}

    if operation == "scheduler_remove":
        scheduler = get_task_scheduler()
        scheduler.remove_task(data.get("name", ""))
        return {"removed": True, "name": data.get("name", "")}

    if operation == "scheduler_list":
        scheduler = get_task_scheduler()
        jobs = getattr(scheduler, "_jobs", {})
        return {"jobs": [{"name": k, **({} if not isinstance(v, dict)
                                        else {kk: vv for kk, vv in v.items()
                                              if kk != "job"})}
                         for k, v in jobs.items()],
                "running": bool(getattr(scheduler, "_running", False))}

    if operation == "scheduler_start":
        get_task_scheduler().start()
        return {"started": True}

    if operation == "scheduler_stop":
        get_task_scheduler().stop()
        return {"stopped": True}

    # ── Context manager ─────────────────────────────────────────────────
    if operation == "context_info":
        from chat_history.context_manager import ContextManager
        cm = ContextManager()
        messages = data.get("messages", []) or []
        return {
            "message_count": len(messages),
            "token_estimate": cm.count_message_tokens(messages),
            "needs_compaction": cm.needs_compaction(messages),
        }

    # ── Session state ───────────────────────────────────────────────────
    if operation == "session_state":
        from chat_history.context_manager import SessionState
        state = SessionState.load()
        return {"session": {"session_id": state.session_id,
                            "saved_at": state.saved_at}}

    raise ValueError(f"unknown persistence operation: {operation!r}")


# ══════════════════════════════════════════════════════════════════════════════
# IPP v0.2.8 surface
# ══════════════════════════════════════════════════════════════════════════════

def ipp_definition() -> IPPDefinition:
    """Load the declarative IPP Json File for this folder (F)."""
    return load_definition_file(_JSON_PATH)


def get_ipp_executor() -> IPPExecutor:
    """The folder's constructed IPP Executor (Ξ)."""
    from chat_history.ipp_object import get_ipp_object
    return get_ipp_object().executor


def ipp_executor() -> IPPExecutor:
    """Register + return the chat_history.persistence executor (compat name)."""
    register_ipp()
    return get_ipp_executor()


def execute_ipp(payload: dict[str, Any],
                context: Optional[ExecutionContext] = None) -> ExecutionResult:
    """Execute a persistence operation through the full guardrail envelope."""
    register_ipp()
    return get_registry().execute(NODE_ID, payload, context)


def register_ipp() -> str:
    """Register the chat_history.persistence node in the registry."""
    get_registry().register_folder(_JSON_PATH.parent)
    return NODE_ID
