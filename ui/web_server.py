# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
Codex Local — Web Server (Flask)

A Flask web server that provides:
  1. A REST API for the AI agent, tools, scheduler, and config
  2. A single-page application (SPA) at the root route

IPP Architecture:
  All engines accessed via ACP (agents/api) — no direct imports.
  All tools accessed via MCP (tools/api) — per-engine catalog supported.
"""

import json
import threading
import sys
import os
import re
from pathlib import Path
from flask import Flask, request, jsonify, Response, stream_with_context

# Ensure the project root is on sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import Config
from agents import resolve_engine, get_engine_registry, ENGINE_DEFAULTS, list_engines
from tools import (
    tool_read_file, tool_write_file, tool_list_directory,
    tool_shell_command, tool_search_files, tool_grep_search,
    get_plans, get_sub_agents, get_pending_questions,
    list_all_tools, get_tool_catalog,
    get_engine_tool_defs, get_engine_tool_count,
    get_engine_tools,
    execute_ipp as execute_tool_ipp,
)
from chat_history import TaskScheduler, get_project_manager, ContextManager
from chat_history import execute_ipp as execute_history_ipp
from knowledge_graph import get_knowledge_graph
from reference import get_reference_manager

# ══════════════════════════════════════════════════════════════════════════════
# Flask App Setup
# ══════════════════════════════════════════════════════════════════════════════

app = Flask(__name__, static_folder=None)

# ══════════════════════════════════════════════════════════════════════════════
# Global State (generic engine support via registry)
# ══════════════════════════════════════════════════════════════════════════════

_agents: dict[str, object] = {}
_agent_engine_types: dict[str, str] = {}
_agent_lock = threading.RLock()

def _get_agent(session_key: str = "_default", engine_type: str = None):
    """Get or create an IPP engine for the given session.

    If engine_type differs from the stored type, destroys the old agent
    and creates a new one with the correct preset.
    """
    key = session_key or "_default"
    with _agent_lock:
        # If engine_type is explicitly provided and differs from stored, switch
        if engine_type is not None:
            stored_type = _agent_engine_types.get(key, "")
            if stored_type and stored_type != engine_type:
                if key in _agents:
                    old_agent = _agents.pop(key)
                    if hasattr(old_agent, 'reset'):
                        old_agent.reset()
            _agent_engine_types[key] = engine_type
        else:
            engine_type = _agent_engine_types.get(key, get_engine_registry().default_id)

        if key not in _agents:
            engine = resolve_engine(engine_id=engine_type, mode="agent")
            if re.fullmatch(r"[a-f0-9]{32}|_default", key):
                saved = execute_history_ipp({"operation": "get_conversation",
                                             "data": {"id": key}})
                conversation = (saved.output or {}).get("conversation") if saved.ok else None
                if (isinstance(conversation, dict) and
                        conversation.get("engine_type") == engine_type and
                        isinstance(conversation.get("state"), list)):
                    engine.messages.extend(conversation["state"])
            _agents[key] = engine
            tc = getattr(engine, 'tool_count', '?')
            print(f"[SESSION] Created agent for: {key} (engine={engine_type}, tools={tc})", flush=True)
        return _agents[key]

def _get_agent_engine_type(session_key: str = "_default") -> str:
    """Get current engine type for a session (ACP query)."""
    return _agent_engine_types.get(session_key or "_default",
                                   get_engine_registry().default_id)

def _switch_engine(session_key: str, engine_type: str) -> dict:
    """Switch engine type for a session. ACP-level operation."""
    key = session_key or "_default"
    reg = get_engine_registry()
    if not reg.get(engine_type):
        return {"status": "error",
                "error": f"Unknown engine: {engine_type!r}",
                "available": [e.id for e in reg.list_enabled()]}

    with _agent_lock:
        old_et = _agent_engine_types.get(key, reg.default_id)
        new_agent = _get_agent(key, engine_type)
        tc = getattr(new_agent, 'tool_count', '?')
        return {
            "status": "ok",
            "previous": old_et,
            "current": engine_type,
            "tool_count": tc,
            "message": f"Switched from {old_et} to {engine_type} engine. "
                       f"Conversation has been reset.",
        }

# Default agent (first registered engine)
_default_agent = _get_agent()
reg = get_engine_registry()
print(f"[STARTUP] Default engine: {reg.default_id} (tools={getattr(_default_agent, 'tool_count', '?')})", flush=True)
print(f"[STARTUP] Available engines: {[e.id for e in reg.list_enabled()]}", flush=True)

scheduler = TaskScheduler()
scheduler.set_agent_factory(lambda: _get_agent())

# Context manager for token tracking
_context_manager = ContextManager(workspace_root=str(Config.WORKSPACE_ROOT))


def _save_chat(session_key: str, engine_type: str, agent, message: str, reply: str):
    if not re.fullmatch(r"[a-f0-9]{32}|_default", session_key):
        return
    saved = execute_history_ipp({"operation": "get_conversation", "data": {"id": session_key}})
    existing = (saved.output or {}).get("conversation") if saved.ok else None
    existing = existing if isinstance(existing, dict) else {}
    messages = list(existing.get("messages", []))
    messages.extend([{"role": "user", "content": message},
                     {"role": "assistant", "content": reply}])
    record = {"id": session_key, "title": existing.get("title") if messages[:-2]
              else message[:60], "engine_type": engine_type, "messages": messages,
              "state": list(agent.messages)}
    result = execute_history_ipp({"operation": "save_conversation",
                                  "data": {"conversation": record}})
    if not result.ok or not isinstance(result.output, dict) or "conversation" not in result.output:
        app.logger.warning("Could not persist chat session %s", session_key)


# ══════════════════════════════════════════════════════════════════════════════
# ROUTE: Serve the Web UI
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/")
def index():
    """Serve the single-page application."""
    html_path = Path(__file__).resolve().parent / "templates" / "index.html"
    return html_path.read_text(encoding="utf-8")


# ══════════════════════════════════════════════════════════════════════════════
# ROUTES: Chat API
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/chat", methods=["POST"])
def api_chat():
    """Send a message to the AI agent — returns JSON with reply + steps."""
    data = request.get_json()
    if not data or "message" not in data:
        return jsonify({"error": "Missing 'message' field"}), 400

    user_message = data["message"].strip()
    if not user_message:
        return jsonify({"error": "Message is empty"}), 400

    session_key = data.get("session_key", "_default")
    engine_type = data.get("engine_type")
    # If engine_type specified, use it (ACP resolve with correct preset)
    agent = _get_agent(session_key, engine_type)

    steps = []
    response_text = ""
    tokens = 0
    try:
        with _agent_lock:
            for event in agent.chat_stream(user_message):
                if event.type == "tool_call":
                    steps.append({"type": "tool_call", "tool": event.tool or "", "args": event.args or {}})
                elif event.type == "tool_result":
                    steps.append({"type": "tool_result", "content": str(event.content or "")})
                elif event.type == "thinking":
                    steps.append({"type": "thinking", "content": event.content or ""})
                elif event.type == "text":
                    response_text += (event.content or "")
                elif event.type == "usage" and hasattr(event, 'usage') and event.usage:
                    tokens = event.usage.get("total", 0)
            _save_chat(session_key, _get_agent_engine_type(session_key), agent,
                       user_message, response_text)

        return jsonify({
            "reply": response_text,
            "steps": steps,
            "tokens": tokens or agent.total_tokens_used,
            "session_key": session_key,
            "engine_type": _get_agent_engine_type(session_key),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/chat/stream", methods=["POST"])
def api_chat_stream():
    """Send a message to the AI agent — returns Server-Sent Events stream."""
    data = request.get_json()
    if not data or "message" not in data:
        return jsonify({"error": "Missing 'message' field"}), 400

    user_message = data["message"].strip()
    if not user_message:
        return jsonify({"error": "Message is empty"}), 400

    session_key = data.get("session_key", "_default")
    engine_type = data.get("engine_type")
    agent = _get_agent(session_key, engine_type)

    def generate():
        """Generator function that yields SSE events."""
        response_text = ""
        steps = []
        failed = False
        try:
            with _agent_lock:
                for event in agent.chat_stream(user_message):
                    sse_data = {"type": event.type}
                    if event.type == "text":
                        sse_data["content"] = event.content or ""
                        response_text += (event.content or "")
                    elif event.type == "thinking":
                        sse_data["content"] = event.content or ""
                    elif event.type == "tool_call":
                        sse_data["tool"] = event.tool or ""
                        sse_data["args"] = event.args or {}
                        steps.append({"type": "tool_call", "tool": event.tool or "", "args": event.args or {}})
                    elif event.type == "tool_result":
                        sse_data["tool"] = event.tool or ""
                        sse_data["content"] = str(event.content or "")
                        steps.append({"type": "tool_result", "content": str(event.content or "")})
                    elif event.type == "done":
                        sse_data["reply"] = response_text
                        sse_data["steps"] = steps
                        sse_data["tokens"] = agent.total_tokens_used
                        sse_data["engine_type"] = _get_agent_engine_type(session_key)
                    elif event.type == "error":
                        failed = True
                        sse_data["error"] = event.error or ""
                    elif event.type == "aborted":
                        failed = True
                    elif event.type == "usage" and hasattr(event, 'usage') and event.usage:
                        sse_data["tokens"] = event.usage.get("total", 0)
                    elif event.type in ("compaction", "reminder", "approval"):
                        sse_data["content"] = event.content or ""

                    yield f"data: {json.dumps(sse_data, ensure_ascii=False)}\n\n"
                if not failed:
                    _save_chat(session_key, _get_agent_engine_type(session_key), agent,
                               user_message, response_text)
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'error': str(e)}, ensure_ascii=False)}\n\n"

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.route("/api/chat/stop", methods=["POST"])
def api_chat_stop():
    """Stop the currently running agent turn (mid-stream abort).

    The engine's turn loop checks its abort flag inside the LLM delta
    stream, so the running SSE stream ends with an 'error: Turn
    interrupted' event.

    NOTE: the /api/chat/stream handler holds _agent_lock for the
    WHOLE turn, so this handler must NOT acquire it (it would block
    until the turn finishes — defeating the purpose). The dict read
    is atomic enough for this use.
    """
    data = request.get_json() or {}
    session_key = data.get("session_key", "_default")
    agent = _agents.get(session_key)
    if agent is not None and hasattr(agent, "abort"):
        try:
            agent.abort()
        except Exception as e:
            return jsonify({"error": str(e)}), 500
        return jsonify({"stopped": True, "session_key": session_key})
    return jsonify({"stopped": False,
                    "reason": "no active agent for session"})


@app.route("/api/reset", methods=["POST"])
def api_reset():
    """Clear the conversation for a specific session."""
    data = request.get_json() or {}
    session_key = data.get("session_key", "_default")
    agent = _get_agent(session_key)
    agent.reset()
    if re.fullmatch(r"[a-f0-9]{32}|_default", session_key):
        execute_history_ipp({"operation": "delete_conversation", "data": {"id": session_key}})
    return jsonify({
        "status": "ok",
        "message": f"Conversation cleared for session '{session_key}'",
    })


@app.route("/api/history", methods=["GET", "POST"])
def api_history():
    if request.method == "GET":
        result = execute_history_ipp({"operation": "list_conversations"})
        if not result.ok or not isinstance(result.output, dict) or "conversations" not in result.output:
            return jsonify({"error": "History unavailable"}), 500
        return jsonify(result.output)
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid conversation request"}), 400
    engine_type = data.get("engine_type", get_engine_registry().default_id)
    if not isinstance(data, dict) or not get_engine_registry().get(engine_type):
        return jsonify({"error": "Invalid engine"}), 400
    result = execute_history_ipp({"operation": "create_conversation",
                                  "data": {"engine_type": engine_type}})
    if not result.ok or not isinstance(result.output, dict) or "conversation" not in result.output:
        return jsonify({"error": "Cannot create conversation"}), 500
    return jsonify(result.output["conversation"]), 201


@app.route("/api/history/<session_id>", methods=["GET", "DELETE"])
def api_history_item(session_id):
    if request.method == "DELETE":
        result = execute_history_ipp({"operation": "delete_conversation",
                                      "data": {"id": session_id}})
        if not result.ok or not isinstance(result.output, dict) or result.output.get("deleted") is not True:
            return jsonify({"error": "Conversation not found"}), 404
        with _agent_lock:
            _agents.pop(session_id, None)
            _agent_engine_types.pop(session_id, None)
        return jsonify({"deleted": True})
    result = execute_history_ipp({"operation": "get_conversation", "data": {"id": session_id}})
    conversation = (result.output or {}).get("conversation") if result.ok else None
    if not isinstance(conversation, dict):
        return jsonify({"error": "Conversation not found"}), 404
    return jsonify({key: conversation[key] for key in
                    ("id", "title", "engine_type", "updated_at", "messages")})


# ══════════════════════════════════════════════════════════════════════════════
# ROUTE: Engine Switching
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/engine", methods=["GET"])
def api_engine_get():
    """Return all registered engines via IPP ACP discovery.

    Tool counts are computed LIVE from the engines' own toolset
    presets intersected with the registry (the registry metadata
    values are approximations and drift when tool registries change).
    """
    reg = get_engine_registry()
    session_key = request.args.get("session_key", "_default")
    current = _agent_engine_types.get(session_key, reg.default_id)
    engines = list_engines()
    try:
        from tools.copilot.tool_registry import get_tool_registry
        registry_names = set(get_tool_registry().list_names())
        from tools.codex import TOOL_MAP as LEGACY_TOOL_MAP

        def live_count(engine_id: str) -> int:
            if engine_id == "codex":
                return len(LEGACY_TOOL_MAP)
            if engine_id == "grok":
                from agents.grok.definition import TOOLSET_PRESETS
                return len([t for t in TOOLSET_PRESETS.get(
                    "grok-build", []) if t in registry_names])
            if engine_id == "claude":
                from agents.claude.definition import CLAUDE_TOOLSET_PRESETS
                return len([t for t in CLAUDE_TOOLSET_PRESETS.get(
                    "claude-full", []) if t in registry_names])
            # Copilot: the live engine's own advertised count (its
            # tools-service set, consistent with the grounded system
            # prompt) when a session agent exists.
            current_engine = _agent_engine_types.get(session_key,
                                                     reg.default_id)
            with _agent_lock:
                agent = _agents.get(session_key)
            if agent is not None and engine_id == current_engine:
                return int(getattr(agent, "tool_count", len(registry_names)))
            return len(registry_names)

        for info in engines:
            engine_id = info.get("id", "")
            if engine_id:
                info["tool_count"] = live_count(engine_id)
    except Exception as e:  # pragma: no cover
        print(f"[api/engine] live tool counts failed: {e}", flush=True)
    return jsonify({
        "current": current,
        "default": reg.default_id,
        "engines": engines,
    })


@app.route("/api/engine", methods=["POST"])
def api_engine_switch():
    """Switch engine type for a session."""
    data = request.get_json() or {}
    session_key = data.get("session_key", "_default")
    engine_type = data.get("engine_type", "")

    if not engine_type:
        return jsonify({"error": "engine_type is required"}), 400

    reg = get_engine_registry()
    if not reg.get(engine_type):
        return jsonify({
            "error": f"Unknown engine: {engine_type!r}",
            "available": [e.id for e in reg.list_enabled()],
        }), 400

    result = _switch_engine(session_key, engine_type)
    return jsonify(result)


# ══════════════════════════════════════════════════════════════════════════════
# ROUTES: IPP v0.2.2 — the web UI as an IPP client (guardrail-enforced)
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/ipp/nodes", methods=["GET"])
def api_ipp_nodes():
    """Return the IPP registry status: every node, its definition, executor."""
    from ipp.api import auto_register, list_nodes, get_node_info, summary
    auto_register()
    nodes = [get_node_info(n) for n in list_nodes()]
    return jsonify({"summary": summary(), "nodes": nodes})


@app.route("/api/ipp/audit", methods=["GET"])
def api_ipp_audit():
    """Return audit chain status + recent records (provenance, invariant I5)."""
    from ipp.api import audit_verify, audit_read
    ok, detail = audit_verify()
    return jsonify({"verified": ok, "detail": detail,
                    "recent": audit_read(limit=20)})


@app.route("/api/ipp", methods=["POST"])
def api_ipp_dispatch():
    """Execute an IPP node through its full guardrail envelope.

    Body: {"node_id": "knowledge_graph.kgp",
           "payload": {"operation": "stats"},
           "expected_checksum": ""}   # optional integrity verification

    Every call passes: integrity check → policy check → core process →
    output checksum → hash-chained audit record.
    """
    from ipp.api import auto_register, execute
    data = request.get_json() or {}
    node_id = data.get("node_id", "")
    payload = data.get("payload", {}) or {}
    if not node_id:
        return jsonify({"error": "node_id is required"}), 400
    auto_register()
    try:
        result = execute(node_id, payload,
                         expected_checksum=data.get("expected_checksum", ""))
    except Exception as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(result.to_dict())


# ══════════════════════════════════════════════════════════════════════════════
# ROUTE: Tools Catalog — list all tools across all engines
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/tools", methods=["GET"])
def api_tools():
    """Return the tool catalog for one or all engines.

    Query params:
        engine_type  — 'codex', 'copilot', or empty for all
        format       — 'flat' (default) or 'catalog' (grouped by engine)
    """
    engine_type = request.args.get("engine_type", "")
    fmt = request.args.get("format", "flat")
    session_key = request.args.get("session_key", "_default")
    current = _get_agent_engine_type(session_key)

    if fmt == "catalog":
        catalog = get_tool_catalog()
        return jsonify({"current_engine": current, **catalog})

    # Flat format — tools for specific engine or all
    tools = list_all_tools()
    if engine_type:
        if engine_type not in ENGINE_DEFAULTS:
            return jsonify({"error": "Unknown engine"}), 400
        allowed = set(get_engine_tools(engine_type))
        tools = [tool for tool in tools if tool["name"] in allowed]
    # Group by category
    groups: dict[str, list] = {}
    for t in tools:
        cat = t.get("category", "other")
        groups.setdefault(cat, []).append(t)

    return jsonify({
        "current_engine": current,
        "engine_type": engine_type or "all",
        "total": len(tools),
        "by_category": {k: len(v) for k, v in groups.items()},
        "groups": {k: v for k, v in sorted(groups.items())},
    })


@app.route("/api/tools/<name>", methods=["GET"])
def api_tool_details(name):
    result = execute_tool_ipp({"operation": "tool_info", "data": {"tool_name": name}})
    if not result.ok or not isinstance(result.output, dict) or "tool_info" not in result.output:
        return jsonify({"error": "Tool not found"}), 404
    definition = result.output["tool_info"].get("function", {})
    return jsonify({"name": name, "description": definition.get("description", ""),
                    "parameters": definition.get("parameters", {})})


@app.route("/api/tools/run", methods=["POST"])
def api_tool_run():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid tool request"}), 400
    name, arguments = data.get("tool_name"), data.get("arguments")
    if name not in {"current_time", "read_file", "list_directory"}:
        return jsonify({"error": "Run this tool through chat"}), 403
    if not isinstance(arguments, dict):
        return jsonify({"error": "Arguments must be a JSON object"}), 400
    if name != "current_time":
        relative = arguments.get("path", "")
        if not isinstance(relative, str):
            return jsonify({"error": "Invalid workspace path"}), 400
        root = Config.WORKSPACE_ROOT.resolve()
        target = (root / relative).resolve()
        if not target.is_relative_to(root) or any(part.startswith(".") for part in target.relative_to(root).parts):
            return jsonify({"error": "Path is outside the visible workspace"}), 403
    result = execute_tool_ipp({"operation": "execute", "data": {
        "tool_name": name, "arguments": arguments}})
    if not result.ok or not isinstance(result.output, dict) or "result" not in result.output:
        return jsonify({"error": "Tool failed"}), 400
    return jsonify({"result": result.output["result"]})


# ══════════════════════════════════════════════════════════════════════════════
# ROUTES: File & Tool APIs
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/files", methods=["GET"])
def api_files():
    """List files in a directory (default: workspace root)."""
    subpath = request.args.get("path", "")
    result = execute_tool_ipp({"operation": "list_entries", "data": {"path": subpath}})
    valid = result.ok and isinstance(result.output, dict) and isinstance(result.output.get("entries"), list)
    return jsonify(result.output if valid else {"error": "Cannot list directory"}), 200 if valid else 400


@app.route("/api/file/read", methods=["POST"])
def api_file_read():
    """Read a file's contents."""
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid file request"}), 400
    result = execute_tool_ipp({"operation": "read_text", "data": {"path": data.get("path", "")}})
    valid = result.ok and isinstance(result.output, dict) and isinstance(result.output.get("content"), str)
    return jsonify(result.output if valid else {"error": "Cannot read file"}), 200 if valid else 400


@app.route("/api/file/write", methods=["POST"])
def api_file_write():
    """Write/save a file."""
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid file request"}), 400
    result = execute_tool_ipp({"operation": "write_text", "data": {
        "path": data.get("path", ""), "content": data.get("content", "")}})
    valid = result.ok and isinstance(result.output, dict) and result.output.get("saved") is True
    return jsonify(result.output if valid else {"error": "Cannot save file"}), 200 if valid else 400


@app.route("/api/shell", methods=["POST"])
def api_shell():
    """Run a shell command directly (bypasses AI)."""
    data = request.get_json()
    result = tool_shell_command(data.get("command", ""))
    return jsonify({"result": result})


@app.route("/api/search", methods=["POST"])
def api_search():
    """Search files by glob pattern OR text content."""
    data = request.get_json()
    if data.get("pattern"):
        result = tool_search_files(data["pattern"])
    elif data.get("query"):
        result = tool_grep_search(data["query"], data.get("include_pattern"))
    else:
        result = "Provide 'pattern' for file search or 'query' for text search."
    return jsonify({"result": result})


# ══════════════════════════════════════════════════════════════════════════════
# ROUTES: Schedule API
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/schedule", methods=["GET"])
def api_schedule_list():
    """List all scheduled tasks and scheduler status."""
    return jsonify({
        "tasks": scheduler.get_tasks_for_api(),
        "running": scheduler._running
    })


@app.route("/api/schedule", methods=["POST"])
def api_schedule_add():
    """Add a new scheduled AI task."""
    data = request.get_json()
    name = data.get("name", "")
    desc = data.get("description", "")

    if not name or not desc:
        return jsonify({"error": "name and description required"}), 400

    scheduler.add_task(
        name=name,
        task_desc=desc,
        schedule_type=data.get("schedule_type", "interval"),
        interval_minutes=int(data.get("interval_minutes", 60)),
        interval_hours=int(data.get("interval_hours", 1)),
        time_str=data.get("time_str", "09:00"),
        days=data.get("days", None),
        datetime_str=data.get("datetime_str", ""),
        run_immediately=data.get("run_immediately", True),
    )
    return jsonify({"status": "ok", "name": name})


@app.route("/api/schedule/<name>", methods=["DELETE"])
def api_schedule_remove(name):
    """Remove a scheduled task by name."""
    scheduler.remove_task(name)
    return jsonify({"status": "ok", "removed": name})


@app.route("/api/schedule/start", methods=["POST"])
def api_schedule_start():
    """Start the background scheduler thread."""
    scheduler.start()
    return jsonify({"status": "ok", "running": scheduler._running})


@app.route("/api/schedule/stop", methods=["POST"])
def api_schedule_stop():
    """Stop the background scheduler thread."""
    scheduler.stop()
    return jsonify({"status": "ok", "running": scheduler._running})


# ══════════════════════════════════════════════════════════════════════════════
# ROUTE: Config API
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/config", methods=["GET"])
def api_config():
    """Return current configuration with secrets masked."""
    settings = Config.get_provider_settings(Config.LLM_PROVIDER)
    session_key = request.args.get("session_key", "_default")
    return jsonify({
        "model": Config.get_model(),
        "available_models": Config.get_available_models(),
        "provider": Config.LLM_PROVIDER,
        "protocol": Config.LLM_PROTOCOL,
        "base_url": settings["base_url"],
        "api_key": "***" + settings["api_key"][-4:] if settings["api_key"] else "",
        "workspace": str(Config.WORKSPACE_ROOT),
        "active_env": Config.get_active_env(),
        "available_envs": Config.get_available_envs(),
        "pushover_configured": bool(Config.PUSHOVER_USER and Config.PUSHOVER_TOKEN),
        "current_engine": _get_agent_engine_type(session_key),
        "available_engines": get_engine_registry().list_api(),
    })


@app.route("/api/providers", methods=["GET", "POST"])
def api_providers():
    if request.method == "GET":
        return jsonify({
            "active": Config.LLM_PROVIDER,
            "providers": {
                provider: {
                    "base_url": settings["base_url"], "model": settings["model"],
                    "protocol": settings["protocol"],
                    "key_configured": bool(settings["api_key"]),
                    "key_hint": "***" + settings["api_key"][-4:] if settings["api_key"] else "",
                }
                for provider in ("deepseek", "openai")
                for settings in (Config.get_provider_settings(provider),)
            },
        })

    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid provider settings"}), 400
    provider = data.get("provider", "")
    if provider not in ("deepseek", "openai"):
        return jsonify({"error": "Unknown LLM provider"}), 400
    if any(not isinstance(data.get(key, ""), str)
           for key in ("api_key", "base_url", "model", "protocol")):
        return jsonify({"error": "Invalid provider settings"}), 400
    try:
        with _agent_lock:
            Config.save_provider_settings(provider, data.get("api_key", "").strip(),
                                          data.get("base_url", "").strip(),
                                          data.get("model", "").strip(),
                                          data.get("protocol", ""))
            _agents.clear()
        return jsonify({"status": "ok", "active": Config.LLM_PROVIDER})
    except (ValueError, OSError) as error:
        return jsonify({"error": str(error)}), 400


@app.route("/api/providers/check", methods=["POST"])
def api_provider_check():
    """Test the saved key and endpoint without returning credentials or raw SDK errors."""
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid provider"}), 400
    provider = data.get("provider", Config.LLM_PROVIDER)
    if provider not in ("deepseek", "openai"):
        return jsonify({"error": "Unknown LLM provider"}), 400
    settings = Config.get_provider_settings(provider)
    if not settings["api_key"]:
        return jsonify({"status": "error", "error": "No API key saved"}), 400
    try:
        from openai import OpenAI
        with OpenAI(api_key=settings["api_key"], base_url=settings["base_url"],
                timeout=10.0, max_retries=0) as client:
            client.models.list()
    except Exception:
        return jsonify({"status": "error", "error": "Connection failed. Check the saved key and URL."}), 502
    return jsonify({"status": "ok", "message": "Key and URL accepted by provider"})


def _profile_view(profile: dict) -> dict:
    return {key: profile[key] for key in ("id", "name", "provider", "base_url", "model", "protocol")} | {
        "key_configured": bool(profile["api_key"]),
        "key_hint": "***" + profile["api_key"][-4:] if profile["api_key"] else "",
    }


@app.route("/api/profiles", methods=["GET", "POST"])
def api_profiles():
    if request.method == "GET":
        return jsonify({"active_id": Config.active_profile_id(),
                        "profiles": [_profile_view(profile) for profile in Config.list_profiles()]})
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict) or any(not isinstance(data.get(field, ""), str) for field in
                                          ("name", "provider", "api_key", "base_url", "model", "protocol")):
        return jsonify({"error": "Invalid profile"}), 400
    try:
        profile = Config.save_profile(**{field: data.get(field, "").strip() for field in
                                         ("name", "provider", "api_key", "base_url", "model", "protocol")})
        return jsonify(_profile_view(profile)), 201
    except (ValueError, OSError) as error:
        return jsonify({"error": str(error)}), 400


@app.route("/api/profiles/<profile_id>", methods=["PUT", "DELETE"])
def api_profile_item(profile_id):
    try:
        if request.method == "DELETE":
            Config.delete_profile(profile_id)
            return jsonify({"deleted": True})
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict) or any(not isinstance(data.get(field, ""), str) for field in
                                              ("name", "provider", "api_key", "base_url", "model", "protocol")):
            return jsonify({"error": "Invalid profile"}), 400
        with _agent_lock:
            profile = Config.save_profile(profile_id=profile_id, **{
                field: data.get(field, "").strip() for field in
                ("name", "provider", "api_key", "base_url", "model", "protocol")})
            if profile_id == Config.active_profile_id():
                _agents.clear()
        return jsonify(_profile_view(profile))
    except (ValueError, OSError) as error:
        return jsonify({"error": str(error)}), 400


@app.route("/api/profiles/<profile_id>/activate", methods=["POST"])
def api_profile_activate(profile_id):
    try:
        with _agent_lock:
            profile = Config.activate_profile(profile_id)
            _agents.clear()
        return jsonify({"status": "ok", "active_id": profile_id,
                        "profile": _profile_view(profile)})
    except (ValueError, OSError) as error:
        return jsonify({"error": str(error)}), 400


@app.route("/api/profiles/<profile_id>/check", methods=["POST"])
def api_profile_check(profile_id):
    profile = Config.get_profile(profile_id)
    if not profile:
        return jsonify({"error": "Profile not found"}), 404
    try:
        from openai import OpenAI
        with OpenAI(api_key=profile["api_key"], base_url=profile["base_url"],
                    timeout=10.0, max_retries=0) as client:
            client.models.list()
    except Exception:
        return jsonify({"status": "error", "error": "Connection failed. Check the saved key and URL."}), 502
    return jsonify({"status": "ok", "message": "Key and URL accepted by provider"})


# ══════════════════════════════════════════════════════════════════════════════
# ROUTE: Model Switching API
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/model", methods=["GET"])
def api_model_get():
    """Get the current active model and available models list."""
    return jsonify({
        "active": Config.get_model(),
        "available": Config.get_available_models(),
    })


@app.route("/api/model", methods=["POST"])
def api_model_set():
    """Switch the active AI model at runtime."""
    data = request.get_json()
    model_id = data.get("model", "")
    if Config.set_model(model_id):
        with _agent_lock:
            _agents.clear()
        return jsonify({
            "status": "ok",
            "active": Config.get_model(),
            "message": f"Switched to {model_id}. All chats reset."
        })
    else:
        valid = [m["id"] for m in Config.AVAILABLE_MODELS]
        return jsonify({
            "error": f"Invalid model '{model_id}'. Available: {valid}"
        }), 400


# ══════════════════════════════════════════════════════════════════════════════
# ROUTES: Conda Environment API
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/env", methods=["GET"])
def api_env_get():
    """Get all available conda environments and the currently active one."""
    return jsonify({
        "active": Config.get_active_env(),
        "environments": Config.get_available_envs(),
        "prefix": Config.get_conda_activate_prefix(),
    })


@app.route("/api/env", methods=["POST"])
def api_env_set():
    """Switch the active conda environment."""
    data = request.get_json()
    env_name = data.get("env", "")
    if Config.set_active_env(env_name):
        name_display = env_name or "system default (no conda)"
        return jsonify({
            "status": "ok",
            "active": Config.get_active_env(),
            "prefix": Config.get_conda_activate_prefix(),
            "message": f"Switched to environment: {name_display}"
        })
    else:
        return jsonify({
            "error": f"Unknown environment '{env_name}'"
        }), 400


# ══════════════════════════════════════════════════════════════════════════════
# ROUTE: Tasks & Plans API
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/tasks", methods=["GET"])
def api_tasks():
    """Return AI plans, sub-agents, pending questions, and project state."""
    pm = get_project_manager()
    return jsonify({
        "plans": get_plans(),
        "agents": get_sub_agents(),
        "questions": get_pending_questions(),
        "summary": pm.get_summary(),
    })


# ══════════════════════════════════════════════════════════════════════════════
# ROUTES: Project & Task CRUD
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/projects", methods=["GET"])
def api_projects_list():
    """List all projects or get a specific one."""
    pm = get_project_manager()
    pid = request.args.get("id")
    if pid:
        proj = pm.get_project(pid)
        if proj:
            return jsonify(proj)
        return jsonify({"error": "Project not found"}), 404
    return jsonify(pm.list_projects())


@app.route("/api/projects", methods=["POST"])
def api_projects_create():
    """Create a new project."""
    data = request.get_json() or {}
    name = data.get("name", "").strip()
    if not name:
        return jsonify({"error": "Project name is required"}), 400
    proj = get_project_manager().create_project(name, data.get("description", ""))
    return jsonify(proj)


@app.route("/api/projects/<pid>", methods=["DELETE"])
def api_projects_delete(pid):
    """Delete a project."""
    pm = get_project_manager()
    if pm.delete_project(pid):
        return jsonify({"status": "ok"})
    return jsonify({"error": "Project not found"}), 404


@app.route("/api/projects/active", methods=["POST"])
def api_projects_set_active():
    """Set the active project."""
    data = request.get_json() or {}
    pid = data.get("id", "")
    pm = get_project_manager()
    if pm.set_active_project(pid):
        return jsonify({"active": pid, "status": "ok"})
    return jsonify({"error": "Project not found"}), 404


@app.route("/api/projects/<pid>/tasks", methods=["GET"])
def api_tasks_list(pid):
    """List tasks for a project."""
    pm = get_project_manager()
    proj = pm.get_project(pid)
    if not proj:
        return jsonify({"error": "Project not found"}), 404
    return jsonify(proj.get("tasks", []))


@app.route("/api/projects/<pid>/tasks", methods=["POST"])
def api_tasks_create(pid):
    """Create a task."""
    data = request.get_json() or {}
    title = data.get("title", "").strip()
    if not title:
        return jsonify({"error": "Task title is required"}), 400
    task = get_project_manager().create_task(
        pid, title,
        data.get("description", ""),
        data.get("priority", "medium"),
        data.get("assignee", "codex"),
    )
    if "error" in task:
        return jsonify(task), 404
    return jsonify(task)


@app.route("/api/projects/<pid>/tasks/<tid>", methods=["PATCH"])
def api_tasks_update(pid, tid):
    """Update a task."""
    data = request.get_json() or {}
    task = get_project_manager().update_task(pid, tid, data)
    if task is None:
        return jsonify({"error": "Project or task not found"}), 404
    return jsonify(task)


@app.route("/api/projects/<pid>/tasks/<tid>", methods=["DELETE"])
def api_tasks_delete(pid, tid):
    """Delete a task."""
    pm = get_project_manager()
    if pm.delete_task(pid, tid):
        return jsonify({"status": "ok"})
    return jsonify({"error": "Project or task not found"}), 404


# ══════════════════════════════════════════════════════════════════════════════
# ROUTES: Global Tasks (project-independent)
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/global/tasks", methods=["GET"])
def api_global_tasks_list():
    """List all global tasks."""
    return jsonify(get_project_manager().list_global_tasks())


@app.route("/api/global/tasks", methods=["POST"])
def api_global_tasks_create():
    """Create a global task."""
    data = request.get_json() or {}
    title = data.get("title", "").strip()
    if not title:
        return jsonify({"error": "Task title is required"}), 400
    task = get_project_manager().create_global_task(
        title, data.get("description", ""), data.get("priority", "medium"))
    return jsonify(task)


@app.route("/api/global/tasks/<tid>", methods=["PATCH"])
def api_global_tasks_update(tid):
    """Update a global task."""
    data = request.get_json() or {}
    task = get_project_manager().update_global_task(tid, data)
    if task is None:
        return jsonify({"error": "Task not found"}), 404
    return jsonify(task)


@app.route("/api/global/tasks/<tid>", methods=["DELETE"])
def api_global_tasks_delete(tid):
    """Delete a global task."""
    if get_project_manager().delete_global_task(tid):
        return jsonify({"status": "ok"})
    return jsonify({"error": "Task not found"}), 404


# ══════════════════════════════════════════════════════════════════════════════
# ROUTES: Knowledge Graph API (KGP)
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/knowledge-graph", methods=["GET"])
def api_kg_get():
    """Return knowledge graph stats or all nodes/edges."""
    kg = get_knowledge_graph()
    detail = request.args.get("detail", "")
    if detail == "all":
        export = kg.export_json()
        return jsonify(export)
    return jsonify(kg.stats())


@app.route("/api/knowledge-graph/node", methods=["POST"])
def api_kg_add_node():
    """Add a node to the knowledge graph."""
    data = request.get_json() or {}
    node_id = data.get("id", "")
    if not node_id:
        return jsonify({"error": "Node id is required"}), 400
    node = get_knowledge_graph().add_node(
        node_id=node_id,
        type=data.get("type", "concept"),
        label=data.get("label", node_id),
        properties=data.get("properties", {}),
    )
    get_knowledge_graph().save()
    return jsonify(node.to_dict())


@app.route("/api/knowledge-graph/node/<node_id>", methods=["GET"])
def api_kg_get_node(node_id):
    """Get a single node by ID."""
    node = get_knowledge_graph().get_node(node_id)
    if not node:
        return jsonify({"error": "Node not found"}), 404
    return jsonify({
        "node": node.to_dict(),
        "edges": [e.to_dict() for e in get_knowledge_graph().get_edges(node_id)],
    })


@app.route("/api/knowledge-graph/node/<node_id>", methods=["DELETE"])
def api_kg_delete_node(node_id):
    """Delete a node and its edges."""
    if get_knowledge_graph().delete_node(node_id):
        get_knowledge_graph().save()
        return jsonify({"status": "ok", "deleted": node_id})
    return jsonify({"error": "Node not found"}), 404


@app.route("/api/knowledge-graph/edge", methods=["POST"])
def api_kg_add_edge():
    """Add an edge between two nodes."""
    data = request.get_json() or {}
    source = data.get("source", "")
    target = data.get("target", "")
    relation = data.get("relation", "")
    if not source or not target or not relation:
        return jsonify({"error": "source, target, and relation are required"}), 400
    edge = get_knowledge_graph().add_edge(source, target, relation, data.get("properties", {}))
    if not edge:
        return jsonify({"error": "Source or target node not found"}), 404
    get_knowledge_graph().save()
    return jsonify(edge.to_dict())


@app.route("/api/knowledge-graph/query", methods=["GET"])
def api_kg_query():
    """Query nodes by type, label, or property."""
    kg = get_knowledge_graph()
    result = kg.query(
        type_filter=request.args.get("type"),
        label_filter=request.args.get("label"),
        property_filter=json.loads(request.args.get("properties", "{}")),
    )
    return jsonify({
        "nodes": [n.to_dict() for n in result.nodes],
        "edges": [e.to_dict() for e in result.edges],
        "total_nodes": result.total_nodes,
        "total_edges": result.total_edges,
    })


@app.route("/api/knowledge-graph/traverse", methods=["GET"])
def api_kg_traverse():
    """BFS traversal from a start node."""
    start_id = request.args.get("start", "")
    if not start_id:
        return jsonify({"error": "start parameter required"}), 400
    max_depth = int(request.args.get("max_depth", 3))
    relation_filter = request.args.get("relation")
    result = get_knowledge_graph().traverse(start_id, max_depth, relation_filter)
    return jsonify({
        "nodes": [n.to_dict() for n in result.nodes],
        "edges": [e.to_dict() for e in result.edges],
        "total_nodes": result.total_nodes,
        "total_edges": result.total_edges,
    })


@app.route("/api/knowledge-graph/search", methods=["GET"])
def api_kg_search():
    """Full-text search across node labels, types, and properties."""
    q = request.args.get("q", "")
    if not q:
        return jsonify({"error": "q parameter required"}), 400
    result = get_knowledge_graph().search(q)
    return jsonify({
        "query": q,
        "nodes": [n.to_dict() for n in result.nodes],
        "edges": [e.to_dict() for e in result.edges],
        "count": len(result.nodes),
    })


# ══════════════════════════════════════════════════════════════════════════════
# ROUTES: Reference API (RP)
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/reference", methods=["GET"])
def api_ref_list():
    """List stored papers (optionally filtered)."""
    ref = get_reference_manager()
    category = request.args.get("category")
    tag = request.args.get("tag")
    limit = int(request.args.get("limit", 100))
    papers = ref.list_papers(category=category, tag=tag, limit=limit)
    return jsonify({
        "total": len(papers),
        "papers": [p.to_dict() for p in papers],
        "stats": ref.stats(),
    })


@app.route("/api/reference/arxiv", methods=["POST"])
def api_ref_search_arxiv():
    """Search ArXiv API and store results."""
    data = request.get_json() or {}
    query = data.get("query", "")
    if not query:
        return jsonify({"error": "query is required"}), 400
    max_results = int(data.get("max_results", 10))
    categories = data.get("categories")
    ref = get_reference_manager()
    papers = ref.search_arxiv(query, max_results=max_results, categories=categories)
    ref.save()
    return jsonify({
        "query": query,
        "count": len(papers),
        "papers": [p.to_dict() for p in papers],
    })


@app.route("/api/reference/fetch", methods=["POST"])
def api_ref_fetch():
    """Fetch a single paper by ArXiv ID and optionally download PDF."""
    data = request.get_json() or {}
    arxiv_id = data.get("arxiv_id", "")
    if not arxiv_id:
        return jsonify({"error": "arxiv_id is required"}), 400
    ref = get_reference_manager()
    paper = ref.fetch_paper(arxiv_id)
    if not paper:
        return jsonify({"error": f"Paper {arxiv_id} not found"}), 404

    download = data.get("download", False)
    local_path = None
    if download:
        local_path = ref.download_paper(arxiv_id)

    ref.save()
    result = paper.to_dict()
    if local_path:
        result["local_pdf_path"] = local_path
    return jsonify(result)


@app.route("/api/reference/search", methods=["GET"])
def api_ref_search_local():
    """Full-text search across locally stored papers."""
    q = request.args.get("q", "")
    if not q:
        return jsonify({"error": "q parameter required"}), 400
    papers = get_reference_manager().search_papers(q)
    return jsonify({
        "query": q,
        "count": len(papers),
        "papers": [p.to_dict() for p in papers],
    })


@app.route("/api/reference/paper/<arxiv_id>", methods=["DELETE"])
def api_ref_delete_paper(arxiv_id):
    """Remove a paper from the local dataset."""
    if get_reference_manager().remove_paper(arxiv_id):
        get_reference_manager().save()
        return jsonify({"status": "ok", "removed": arxiv_id})
    return jsonify({"error": "Paper not found"}), 404


@app.route("/api/reference/tag", methods=["POST"])
def api_ref_tag():
    """Tag a paper."""
    data = request.get_json() or {}
    arxiv_id = data.get("arxiv_id", "")
    tag = data.get("tag", "")
    if not arxiv_id or not tag:
        return jsonify({"error": "arxiv_id and tag are required"}), 400
    paper = get_reference_manager().tag_paper(arxiv_id, tag)
    if not paper:
        return jsonify({"error": "Paper not found"}), 404
    get_reference_manager().save()
    return jsonify(paper.to_dict())


@app.route("/api/reference/notes", methods=["POST"])
def api_ref_notes():
    """Add notes to a paper."""
    data = request.get_json() or {}
    arxiv_id = data.get("arxiv_id", "")
    notes = data.get("notes", "")
    if not arxiv_id:
        return jsonify({"error": "arxiv_id is required"}), 400
    paper = get_reference_manager().add_paper_notes(arxiv_id, notes)
    if not paper:
        return jsonify({"error": "Paper not found"}), 404
    get_reference_manager().save()
    return jsonify(paper.to_dict())


@app.route("/api/reference/export", methods=["GET"])
def api_ref_export():
    """Export dataset as JSON or BibTeX."""
    fmt = request.args.get("format", "json")
    ref = get_reference_manager()
    if fmt == "bibtex":
        arxiv_ids = request.args.get("ids", "")
        ids_list = [x.strip() for x in arxiv_ids.split(",")] if arxiv_ids else None
        bibtex = ref.export_bibtex(ids_list)
        return Response(bibtex, mimetype="text/plain")
    return jsonify(ref.export_json())


# ══════════════════════════════════════════════════════════════════════════════
# Server Launcher
# ══════════════════════════════════════════════════════════════════════════════

def start_web(host="127.0.0.1", port=5050, debug=False):
    """Start the Flask development server.

    Boots the full IPP v0.2.8 topology first (platform.harness +
    every registered node) so all API routes dispatch through the
    guardrail envelope.
    """
    try:
        from ipp.api import auto_register, summary
        count = auto_register()
        s = summary()
        print(f"[IPP v0.2.8] {s['total_nodes']} nodes registered "
              f"({count} json files), {s['constructed']} constructed")
    except Exception as e:  # pragma: no cover
        print(f"[IPP v0.2.8] boot failed: {e}")
    print(f"""
+==================================================+
|   Codex Local Web UI                              |
|                                                   |
|   Open in browser: http://{host}:{port}           |
|   Press Ctrl+C to stop                            |
+==================================================+
""")
    app.run(host=host, port=port, debug=debug, threaded=True)


# Allow running this file directly for development
if __name__ == "__main__":
    start_web(debug=True)
