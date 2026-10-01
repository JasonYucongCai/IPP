# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/copilot/builtin_tools.py — Built-in chat tools (VS Code port)

Port of vscode-main/.../chat/common/tools/builtinTools/:

  manageTodoListTool.ts  → manage_todo_list  (IChatTodoListContent)
  taskCompleteTool.ts    → task_complete     (task/plan UI signal)
  askQuestionsTool.ts    → vscode_askQuestions (elicitation state)
  reviewPlanTool.ts      → vscode_reviewPlan   (IChatPlanReview card)
  runSubagentTool.ts     → runSubagent         (depth limit, isolated turn)
  confirmationTool.ts    → vscode_get_confirmation
  tools.ts               → BuiltinToolsContribution (registers all)

The tools service is a process-wide singleton, so tool implementations
resolve the engine and its BuiltinToolState PER INVOCATION from
invocation.context — never from registration-time closures.
"""

from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from agents.copilot.protocol import (TodoList, ToolConfirmationMessages,
                                     ToolResult)
from agents.copilot.tools_service import (LanguageModelToolsService, ToolData,
                                          ToolImpl, ToolSet,
                                          PreparedToolInvocation)

logger = logging.getLogger("codex.builtin_tools")

MAX_SUBAGENT_DEPTH = 3


@dataclass
class PlanReviewState:
    """IChatPlanReview card state (reviewPlanTool)."""
    title: str = ""
    content: str = ""
    actions: list = field(default_factory=list)   # [{id, label, isDefault}]
    feedback: str = ""
    chosen_action: Optional[str] = None
    plan_file_uri: str = ""

    def to_dict(self) -> dict:
        return {
            "kind": "planReview",
            "title": self.title,
            "content": self.content,
            "actions": self.actions,
            "feedback": self.feedback,
            "chosenAction": self.chosen_action,
        }


@dataclass
class ElicitationState:
    """IChatElicitationRequest state (askQuestionsTool)."""
    id: str = ""
    questions: list = field(default_factory=list)
    answered: bool = False
    answers: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"kind": "elicitationRequest", "id": self.id,
                "questions": self.questions, "answered": self.answered,
                "answers": self.answers}


class BuiltinToolState:
    """Session-scoped state the built-in tools drive (engine-owned)."""

    def __init__(self):
        self.todo_list = TodoList()
        self.plan_review: Optional[PlanReviewState] = None
        self.elicitations: dict[str, ElicitationState] = {}
        self.task_completed: Optional[str] = None
        self._lock = threading.Lock()

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "todos": self.todo_list.to_dict(),
                "planReview": (self.plan_review.to_dict()
                               if self.plan_review else None),
                "taskCompleted": self.task_completed,
                "elicitations": [e.to_dict()
                                 for e in self.elicitations.values()],
            }

    def reset(self) -> None:
        with self._lock:
            self.todo_list = TodoList()
            self.plan_review = None
            self.elicitations.clear()
            self.task_completed = None


# ══════════════════════════════════════════════════════════════════════════════
# Tool implementations
# ══════════════════════════════════════════════════════════════════════════════

def _manage_todo_list(state: BuiltinToolState, params: dict) -> ToolResult:
    """manage_todo_list — add/update/markComplete/markIncomplete/remove/list."""
    operation = params.get("operation", "list")
    try:
        if operation == "add":
            label = params.get("label") or params.get("task", "")
            if not label:
                return ToolResult.text("[ERROR] 'label' is required")
            entry = state.todo_list.add(label)
            return ToolResult.text(
                f"Added todo [{entry.id}]: {entry.label}",
                tool_specific_data=state.todo_list.to_dict())
        if operation == "update":
            entry = state.todo_list.update(str(params.get("id", "")),
                                           label=params.get("label"))
            if entry is None:
                return ToolResult.text("[ERROR] Unknown todo id")
            return ToolResult.text(f"Updated todo [{entry.id}]",
                                   tool_specific_data=state.todo_list.to_dict())
        if operation in ("markComplete", "mark_complete"):
            entry = state.todo_list.update(str(params.get("id", "")),
                                           status="completed")
            if entry is None:
                return ToolResult.text("[ERROR] Unknown todo id")
            return ToolResult.text(
                f"Completed todo [{entry.id}]: {entry.label}",
                tool_specific_data=state.todo_list.to_dict())
        if operation in ("markIncomplete", "mark_incomplete"):
            entry = state.todo_list.update(str(params.get("id", "")),
                                           status="pending")
            if entry is None:
                return ToolResult.text("[ERROR] Unknown todo id")
            return ToolResult.text(f"Marked todo [{entry.id}] incomplete",
                                   tool_specific_data=state.todo_list.to_dict())
        if operation == "remove":
            if not state.todo_list.remove(str(params.get("id", ""))):
                return ToolResult.text("[ERROR] Unknown todo id")
            return ToolResult.text("Removed todo",
                                   tool_specific_data=state.todo_list.to_dict())
        if operation == "list":
            todos = state.todo_list.list()
            if not todos:
                return ToolResult.text("Todo list is empty.")
            icon = {"pending": " ", "inProgress": "…",
                    "completed": "x"}
            lines = [f"[{icon.get(t.status, ' ')}] {t.label}"
                     for t in todos]
            return ToolResult.text("\n".join(lines),
                                   tool_specific_data=state.todo_list.to_dict())
        return ToolResult.text(
            f"[ERROR] Unknown operation: {operation!r}. Valid: add, update, "
            "markComplete, markIncomplete, remove, list")
    except Exception as e:
        return ToolResult.text(f"[ERROR] manage_todo_list crashed: {e}",
                               is_error=True)


def _task_complete(state: BuiltinToolState, params: dict) -> ToolResult:
    """task_complete — signal completion with summary/outcome."""
    summary = params.get("summary") or params.get("outcome", "")
    state.task_completed = summary
    return ToolResult.text(
        f"Task completed: {summary}",
        tool_specific_data={"kind": "taskComplete", "summary": summary})


def _ask_questions(state: BuiltinToolState, params: dict,
                   answer_provider: Optional[Callable[[dict], dict]] = None,
                   ) -> ToolResult:
    """vscode_askQuestions — clarifying questions (elicitation)."""
    questions = params.get("questions") or []
    if not questions:
        return ToolResult.text("[ERROR] 'questions' is required")
    elicitation_id = str(uuid.uuid4())[:8]
    elicitation = ElicitationState(id=elicitation_id, questions=questions)
    state.elicitations[elicitation_id] = elicitation

    if answer_provider is not None:
        answers = answer_provider(questions)
        elicitation.answers = answers
        elicitation.answered = True
        body = "\n".join(
            f"- {q.get('header', q.get('question', ''))}: "
            f"{answers.get(q.get('header', ''), '')}"
            for q in questions)
        return ToolResult.text(f"User answers:\n{body}",
                               tool_specific_data=elicitation.to_dict())

    return ToolResult.text(
        f"[ELICITATION {elicitation_id}] Asked the user "
        f"{len(questions)} question(s); waiting for answers.",
        tool_specific_data=elicitation.to_dict())


def _review_plan(state: BuiltinToolState, params: dict,
                 plan_approver: Optional[Callable[[dict], dict]] = None,
                 ) -> ToolResult:
    """vscode_reviewPlan — present a plan for review."""
    content = params.get("content", "")
    actions = params.get("actions") or [{"id": "approve", "label": "Approve",
                                         "isDefault": True}]
    title = params.get("title", "Plan")
    review = PlanReviewState(title=title, content=content, actions=actions)
    state.plan_review = review

    if plan_approver is not None:
        decision = plan_approver({"title": title, "content": content,
                                  "actions": actions})
        review.chosen_action = decision.get("action",
                                            actions[0].get("id"))
        review.feedback = decision.get("feedback", "")
    else:
        review.chosen_action = actions[0].get("id")
        review.feedback = ""

    return ToolResult.text(
        f"[PLAN REVIEW] {review.chosen_action}: {title}",
        tool_specific_data=review.to_dict())


def _run_subagent(engine: Any, params: dict) -> ToolResult:
    """runSubagent — launch an isolated sub-agent (depth-limited)."""
    agent_name = params.get("agent", "")
    prompt = params.get("prompt", "")
    depth = int(params.get("depth", 1) or 1)
    if not agent_name or not prompt:
        return ToolResult.text("[ERROR] 'agent' and 'prompt' are required")
    if depth > MAX_SUBAGENT_DEPTH:
        return ToolResult.text(
            f"[ERROR] Sub-agent depth {depth} exceeds the maximum of "
            f"{MAX_SUBAGENT_DEPTH}")
    runner = getattr(engine, "run_subagent", None)
    if runner is None:
        return ToolResult.text("[ERROR] Sub-agents are not available",
                               is_error=True)
    result = runner(agent_name, prompt, depth=depth)
    if result is None:
        return ToolResult.text(f"[ERROR] Unknown sub-agent: {agent_name}",
                               is_error=True)
    if isinstance(result, str):
        return ToolResult.text(
            f"Subagent output ({agent_name}):\n{result}",
            tool_specific_data={"kind": "subagent", "agent": agent_name})
    return ToolResult.text(
        f"Subagent output ({agent_name}):\n{result.output}",
        tool_specific_data={"kind": "subagent", "agent": agent_name,
                            "ok": result.ok})


def _get_confirmation(params: dict,
                      confirmer: Optional[Callable] = None,
                      ) -> ToolResult:
    """vscode_get_confirmation — the demo confirmation tool."""
    title = params.get("title", "Confirm")
    message = params.get("message", "")
    options = params.get("options") or []
    if confirmer is None:
        return ToolResult.text(f"[DENIED] Confirmation '{title}' denied "
                               "(headless)")
    decision = confirmer(title, message, options)
    return ToolResult.text(f"Confirmation '{title}': {decision}")


# ══════════════════════════════════════════════════════════════════════════════
# Registration — port of BuiltinToolsContribution
# ══════════════════════════════════════════════════════════════════════════════

def _state_for(invocation: Any) -> BuiltinToolState:
    """Resolve the engine's built-in state from the invocation context."""
    context = getattr(invocation, "context", None) or {}
    state = context.get("builtin_state")
    if state is None:
        engine = context.get("engine")
        state = getattr(engine, "builtin_state", None)
    if state is None:
        raise RuntimeError("no builtin state in invocation context")
    return state


def _engine_for(invocation: Any) -> Any:
    context = getattr(invocation, "context", None) or {}
    engine = context.get("engine")
    if engine is None:
        raise RuntimeError("no engine in invocation context")
    return engine


def register_builtin_tools(service: LanguageModelToolsService) -> ToolSet:
    """Port of BuiltinToolsContribution — registers every built-in tool.

    Tool implementations resolve engine + state per invocation from
    invocation.context (the service is a process-wide singleton).
    """
    tool_set = service.create_tool_set("internal", "builtin",
                                       reference_name="builtin")

    # ── manage_todo_list ────────────────────────────────────────────
    service.register_tool(ToolData(
        id="manage_todo_list", source="internal",
        display_name="Todo list", tool_reference_name="manageTodoList",
        model_description="Manage a structured todo list to track "
                          "progress and plan tasks throughout your coding "
                          "session.",
        user_description="Manage the session todo list",
        input_schema={"type": "object", "properties": {
            "operation": {"type": "string", "enum": [
                "add", "update", "markComplete", "markIncomplete",
                "remove", "list"]},
            "id": {"type": "string"},
            "label": {"type": "string"}},
            "required": ["operation"]},
    ), ToolImpl(lambda inv, prog, tok:
                _manage_todo_list(_state_for(inv), inv.parameters)))

    # ── task_complete ──────────────────────────────────────────────
    service.register_tool(ToolData(
        id="task_complete", source="internal",
        display_name="Task complete",
        model_description="Signal that the task is complete with a "
                          "summary of the outcome.",
        user_description="Mark the task as complete",
        input_schema={"type": "object", "properties": {
            "summary": {"type": "string"},
            "outcome": {"type": "string"}}},
    ), ToolImpl(lambda inv, prog, tok:
                _task_complete(_state_for(inv), inv.parameters)))

    # ── vscode_askQuestions ─────────────────────────────────────────
    service.register_tool(ToolData(
        id="vscode_askQuestions", source="internal",
        display_name="Ask questions",
        model_description="Ask the user a small number of clarifying "
                          "questions before proceeding.",
        user_description="Ask clarifying questions",
        input_schema={"type": "object", "properties": {
            "questions": {"type": "array", "items": {"type": "object"}}},
            "required": ["questions"]},
    ), ToolImpl(lambda inv, prog, tok:
                _ask_questions(
                    _state_for(inv), inv.parameters,
                    getattr(_engine_for(inv), "_answer_questions_headless",
                            None))))

    # ── vscode_reviewPlan ───────────────────────────────────────────
    service.register_tool(ToolData(
        id="vscode_reviewPlan", source="internal",
        display_name="Review plan",
        model_description="Present a plan to the user for review. "
                          "The user can approve, reject, or provide "
                          "feedback.",
        user_description="Present a plan for review",
        input_schema={"type": "object", "properties": {
            "title": {"type": "string"},
            "content": {"type": "string"},
            "actions": {"type": "array"}},
            "required": ["content"]},
    ), ToolImpl(lambda inv, prog, tok:
                _review_plan(
                    _state_for(inv), inv.parameters,
                    getattr(_engine_for(inv), "_approve_plan_headless",
                            None))))

    # ── runSubagent ─────────────────────────────────────────────────
    service.register_tool(ToolData(
        id="runSubagent", source="internal",
        display_name="Run sub-agent",
        tool_reference_name="runSubagent",
        model_description="Launch a new agent to handle complex, "
                          "multi-step tasks autonomously. Returns the "
                          "sub-agent's final output.",
        user_description="Launch a sub-agent",
        input_schema={"type": "object", "properties": {
            "agent": {"type": "string"},
            "prompt": {"type": "string"},
            "depth": {"type": "integer"}},
            "required": ["agent", "prompt"]},
    ), ToolImpl(lambda inv, prog, tok:
                _run_subagent(_engine_for(inv), inv.parameters)))

    # ── vscode_get_confirmation ─────────────────────────────────────
    service.register_tool(ToolData(
        id="vscode_get_confirmation", source="internal",
        display_name="Confirmation",
        model_description="Ask the user to confirm an action before "
                          "continuing.",
        user_description="Ask for confirmation",
        can_request_pre_approval=True,
        input_schema={"type": "object", "properties": {
            "title": {"type": "string"},
            "message": {"type": "string"},
            "options": {"type": "array"}},
            "required": ["title"]},
    ), ToolImpl(lambda inv, prog, tok:
                _get_confirmation(
                    inv.parameters,
                    getattr(_engine_for(inv), "_confirm_headless", None)),
                prepare=lambda inv: PreparedToolInvocation(
                    confirmation_messages=ToolConfirmationMessages(
                        title=inv.parameters.get("title", "Confirm"),
                        message=inv.parameters.get("message", "")))))

    return tool_set
