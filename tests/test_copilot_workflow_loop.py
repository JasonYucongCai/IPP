# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tests/test_copilot_workflow_loop.py — Copilot chat integration suite

Offline verification of the VS Code chat integration port in
agents/copilot/ (mapped from vscode-main/src/vs/workbench/contrib/chat):

  1. Request parser      — @agent /command #tool tokenization
  2. Chat protocol       — parts messages, OpenAI flattening, request/
                           response models, invocation state machine
  3. Modes / permission  — ChatModeKind, ChatPermissionLevel
  4. Agent service       — register/invoke/default-agent/detection
  5. Tools service       — registration, per-model filtering, the
                           confirmation gate, headless deny, auto-approve
  6. Confirmation service— combination keys + session grants
  7. Built-in tools      — todo list, task_complete, askQuestions,
                           reviewPlan, runSubagent depth, confirmation
  8. Edit session        — snapshots, streaming edits, keep/undo, diffs
  9. Prompt files        — frontmatter, automatic instructions
  10. Engine loop        — full turn through the architecture
  11. steer/abort/confirm control surface

All model traffic uses FakeProvider — no network, no IPP registry.
Run:  python tests/test_copilot_workflow_loop.py
"""

import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from agents.copilot import (AgentMode, BuiltinToolState, ChatAgentData,
                            ChatAgentImplementation, ChatAgentLocation,
                            ChatAgentRequest, ChatAgentService, ChatEditingSession,
                            ChatMessage, ChatMessageRole, ChatModeKind,
                            ChatPermissionLevel, ChatRequestModel,
                            CodexEngine, ConfirmedReason, EntryState,
                            LanguageModelToolsService, TextPart, ThinkingPart,
                            ToolConfirmKind, ToolConfirmationMessages,
                            ToolConfirmationService, ToolData, ToolImpl,
                            ToolInvocation, ToolResult, ToolResultPart,
                            ToolSet, ToolSetForModel, TodoList, ToolUsePart,
                            message_to_openai_list, combination_key,
                            compute_automatic_instructions, parse_chat_request,
                            parse_permission_level, strip_agent_prefix,
                            tool_matches_model, register_builtin_tools,
                            parse_prompt_file, get_agent_service,
                            get_tools_service)
from agents.copilot.builtin_tools import _run_subagent
from agents.copilot.protocol import ResponseModelState
from agents.copilot.tools_service import PreparedToolInvocation

PASS, FAIL = 0, 0


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}  {detail}")


# ══════════════════════════════════════════════════════════════════════════════
# Fake provider / bridges — no network
# ══════════════════════════════════════════════════════════════════════════════

def _tool_call(tc_id, name, args):
    return SimpleNamespace(
        id=tc_id,
        function=SimpleNamespace(name=name, arguments=json.dumps(args)))


def fake_msg(text="", tool_calls=None, usage=(100, 30)):
    message = SimpleNamespace(content=text, tool_calls=tool_calls or None)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message)],
        usage=SimpleNamespace(prompt_tokens=usage[0],
                              completion_tokens=usage[1],
                              total_tokens=usage[0] + usage[1]))


class FakeProvider:
    def __init__(self, scenarios):
        self.scenarios = list(scenarios)
        self.calls = []
        self._i = 0

    def create_completion_stream(self, messages, tools=None,
                                 temperature=0.3, max_tokens=4096):
        self.calls.append({"messages": messages, "tools": tools})
        scenario = (self.scenarios[self._i]
                    if self._i < len(self.scenarios)
                    else self.scenarios[-1])
        self._i += 1
        if isinstance(scenario, Exception):
            raise scenario

        def gen():
            for kind, data in scenario.get("yields", []):
                yield kind, data
            return scenario["message"]
        return gen()


class FakeBridge:
    """In-memory tool bridge for engine loops."""

    def __init__(self, tools=("fake_tool",), results=None):
        self.tools = list(tools)
        self.results = results or {}
        self.calls = []

    def get_tool_definitions(self, model_id=""):
        return [{"type": "function", "function": {
            "name": name, "description": f"fake {name}",
            "parameters": {"type": "object", "properties": {}}}}
            for name in self.tools]

    def get_tool_count(self):
        return len(self.tools)


def make_engine(provider, *, mode=AgentMode.AGENT, workspace_root="",
                permission_level=None, autopilot=False):
    engine = CodexEngine(mode=mode, workspace_root=workspace_root,
                         autopilot=autopilot,
                         permission_level=permission_level)
    engine._llm_provider = provider
    return engine


# ══════════════════════════════════════════════════════════════════════════════
# 1. Request parser
# ══════════════════════════════════════════════════════════════════════════════

def test_request_parser():
    print("— request parser")
    p = parse_chat_request("@code review this file",
                           known_agents={"code"})
    check("agent part parsed first",
          p.agent_part is not None and p.agent_part.value == "code")
    check("prompt strips @agent", "review this file" in strip_agent_prefix(p))
    check("no stray @ in prompt", "@code" not in strip_agent_prefix(p))

    p2 = parse_chat_request("@code /explain this")
    check("agent subcommand parsed",
          p2.subcommand_part is not None
          and p2.subcommand_part.value == "explain")

    p3 = parse_chat_request("plain message")
    check("plain message has no agent part", p3.agent_part is None)

    p4 = parse_chat_request("fix this", selected_agent="copilot")
    check("selected_agent injected", p4.agent_part is not None
          and p4.agent_part.value == "copilot")


# ══════════════════════════════════════════════════════════════════════════════
# 2. Protocol
# ══════════════════════════════════════════════════════════════════════════════

def test_protocol():
    print("— chat protocol")
    msg = ChatMessage.assistant([
        ToolUsePart(name="read_file", toolCallId="c1",
                    parameters={"path": "a.py"}),
        TextPart(value="Here:")])
    check("tool_use part extracted",
          msg.tool_uses()[0].name == "read_file"
          and msg.tool_uses()[0].toolCallId == "c1")

    flattened = message_to_openai_list([
        ChatMessage(ChatMessageRole.User, [
            ToolResultPart(toolCallId="c1", value="result-1"),
            ToolResultPart(toolCallId="c2", value="result-2")])])
    check("tool results flatten to OpenAI tool messages",
          [m["role"] for m in flattened] == ["tool", "tool"]
          and flattened[0]["tool_call_id"] == "c1"
          and flattened[1]["content"] == "result-2")

    request = ChatRequestModel(message="hello", agent_id="copilot")
    request.response.accept_response_progress(
        {"kind": "markdownContent", "content": "Hi "})
    request.response.accept_response_progress(
        {"kind": "markdownContent", "content": "there"})
    request.response.complete()
    check("response accumulates markdown",
          request.response.final_markdown == "Hi there"
          and request.response.state == ResponseModelState.Complete)
    try:
        request.response.accept_response_progress(
            {"kind": "markdownContent", "content": "x"})
        check("completed response rejects progress", False)
    except RuntimeError:
        check("completed response rejects progress", True)

    key1 = combination_key("t", {"a": 1, "b": 2})
    key2 = combination_key("t", {"b": 2, "a": 1})
    key3 = combination_key("t", {"a": 1, "b": 3})
    check("combination key order-insensitive",
          key1 == key2 and key1 != key3)


# ══════════════════════════════════════════════════════════════════════════════
# 3. Modes / permission levels
# ══════════════════════════════════════════════════════════════════════════════

def test_modes():
    print("— modes / permission levels")
    check("kind values", ChatModeKind.Ask.value == "ask"
          and ChatModeKind.Agent.value == "agent")
    check("no Plan in VS Code kinds",
          {k.value for k in ChatModeKind} == {"ask", "edit", "agent", "plan"})
    check("parse permission levels",
          parse_permission_level("auto-approve")
          == ChatPermissionLevel.AutoApprove
          and parse_permission_level(None) == ChatPermissionLevel.Default)
    check("auto-approve levels",
          ChatPermissionLevel.AutoApprove.is_auto_approve_level()
          and not ChatPermissionLevel.Default.is_auto_approve_level()
          and ChatPermissionLevel.Autopilot.is_autopilot_level())


# ══════════════════════════════════════════════════════════════════════════════
# 4. Agent service
# ══════════════════════════════════════════════════════════════════════════════

def test_agent_service():
    print("— agent service")
    service = ChatAgentService()
    invoked = []

    def invoke(request, progress, history, token):
        invoked.append(request.message)
        return None

    service.register_agent(ChatAgentData(
        id="explore", name="explore", description="Codebase explorer",
        is_default=True,
        locations=[ChatAgentLocation.Panel, ChatAgentLocation.EditorInline],
        modes=[ChatModeKind.Agent, ChatModeKind.Ask]),
        ChatAgentImplementation(invoke=invoke))

    check("get_agent lookup", service.get_agent("explore") is not None)
    check("default agent per location",
          service.get_default_agent(ChatAgentLocation.EditorInline).id
          == "explore")
    request = ChatAgentRequest(request_id="r1", agent_id="explore",
                               message="map the code")
    service.invoke_agent("explore", request, lambda parts: None, [])
    check("invoke_agent reaches the implementation",
          invoked == ["map the code"])

    detected = service.detect_agent_or_command(
        "@explore find the routes", location=ChatAgentLocation.Panel)
    check("detect @agent", detected is not None
          and detected[0].id == "explore")
    check("no detection for plain text",
          service.detect_agent_or_command("hello") is None)


# ══════════════════════════════════════════════════════════════════════════════
# 5. Tools service — registration, filtering, confirmation gate
# ══════════════════════════════════════════════════════════════════════════════

def test_tools_service():
    print("— tools service")
    service = LanguageModelToolsService()
    executed = []

    def invoke(inv, progress, token):
        executed.append((inv.tool_id, inv.parameters))
        return ToolResult.text(f"ok-{inv.tool_id}")

    service.register_tool(ToolData(
        id="gpt5_only", source="internal", display_name="G5",
        model_description="only for gpt5",
        models=[{"family": "gpt5"}]),
        ToolImpl(invoke))
    service.register_tool(ToolData(
        id="everyone", source="internal", display_name="E",
        model_description="for everyone"),
        ToolImpl(invoke))

    check("per-model filtering includes matching family",
          tool_matches_model(service.get_tool("gpt5_only"),
                             {"family": "gpt5"}))
    check("per-model filtering excludes other family",
          not tool_matches_model(service.get_tool("gpt5_only"),
                                 {"family": "deepseek"}))
    gpt5_tools = service.get_tools({"family": "gpt5"})
    deepseek_tools = service.get_tools({"family": "deepseek"})
    check("getTools(model) filters",
          {t.id for t in gpt5_tools} == {"gpt5_only", "everyone"}
          and {t.id for t in deepseek_tools} == {"everyone"})

    # ── confirmation gate: headless deny ─────────────────────────────
    gated = service.create_tool_set("internal", "gated")
    service.register_tool(ToolData(
        id="dangerous", source="internal", display_name="Dangerous",
        model_description="needs confirmation"), ToolImpl(invoke))

    def prepare_dangerous(inv):
        return PreparedToolInvocation(
            confirmation_messages=ToolConfirmationMessages(
                title="Run dangerous?", message="y/n"))

    service.register_tool(ToolData(
        id="dangerous2", source="internal", display_name="Dangerous2",
        model_description="needs confirmation"),
        ToolImpl(invoke, prepare=prepare_dangerous))

    inv = service.begin_tool_call(tool_call_id="d1", tool_id="dangerous2",
                                  parameters={"x": 1})
    result = service.invoke_tool(inv)
    check("headless required confirmation is denied",
          inv.state.value == "cancelled"
          and "[DENIED]" in result.content_text()
          and not executed)

    # ── auto-approve level bypasses the gate ─────────────────────────
    service2 = LanguageModelToolsService()
    service2.set_permission_level(ChatPermissionLevel.AutoApprove)
    service2.register_tool(ToolData(
        id="dangerous2", source="internal", display_name="Dangerous2",
        model_description="needs confirmation"),
        ToolImpl(invoke, prepare=prepare_dangerous))
    inv2 = service2.begin_tool_call(tool_call_id="d2", tool_id="dangerous2",
                                    parameters={"x": 1})
    result2 = service2.invoke_tool(inv2)
    check("AutoApprove bypasses confirmation",
          inv2.state.value == "completed"
          and result2.content_text() == "ok-dangerous2"
          and executed)

    # ── interactive handler approves ─────────────────────────────────
    service3 = LanguageModelToolsService()
    service3.set_confirmation_handler(
        lambda inv: ConfirmedReason(ToolConfirmKind.UserAction))
    service3.register_tool(ToolData(
        id="dangerous2", source="internal", display_name="Dangerous2",
        model_description="needs confirmation"),
        ToolImpl(invoke, prepare=prepare_dangerous))
    inv3 = service3.begin_tool_call(tool_call_id="d3", tool_id="dangerous2",
                                    parameters={"x": 1})
    result3 = service3.invoke_tool(inv3)
    check("interactive handler approves",
          inv3.state.value == "completed"
          and result3.content_text() == "ok-dangerous2")

    # ── tool set registry ────────────────────────────────────────────
    tool_set = ToolSet(id="ts1", reference_name="ts1")
    tool_set.add_tool(service.get_tool("everyone"))
    check("tool set get_tools", [t.id for t in tool_set.get_tools()]
          == ["everyone"])
    filtered_set = ToolSetForModel(tool_set, {"family": "deepseek"})
    check("ToolSetForModel filters", len(filtered_set.get_tools()) == 1)


# ══════════════════════════════════════════════════════════════════════════════
# 6. Confirmation service
# ══════════════════════════════════════════════════════════════════════════════

def test_confirmation_service():
    print("— confirmation service")
    service = ToolConfirmationService()
    service2 = LanguageModelToolsService()

    inv = service2.begin_tool_call(tool_call_id="c1", tool_id="shell",
                                   parameters={"command": "git push"})
    check("no grant initially",
          service.get_pre_confirm_action(inv) is None)
    service.approve_for_session(inv)
    grant = service.get_pre_confirm_action(inv)
    check("session grant hits",
          grant is not None
          and grant.kind == ToolConfirmKind.LmServicePerTool)
    service.reset()
    check("reset clears grants",
          service.get_pre_confirm_action(inv) is None)


# ══════════════════════════════════════════════════════════════════════════════
# 7. Built-in tools
# ══════════════════════════════════════════════════════════════════════════════

def test_builtin_tools():
    print("— built-in tools")
    state = BuiltinToolState()
    service = LanguageModelToolsService()
    register_builtin_tools(service)

    class FakeEngine:
        builtin_state = state

        def run_subagent(self, name, prompt, depth=1):
            return SimpleNamespace(name=name, output="sub-result", ok=True)

        def _answer_questions_headless(self, questions):
            return {q.get("header", f"q{i}"): "a"
                    for i, q in enumerate(questions)}

        def _approve_plan_headless(self, plan):
            return {"action": "approve", "feedback": ""}

        def _confirm_headless(self, title, message, options):
            return "denied (headless)"

    fake = FakeEngine()
    ctx = {"engine": fake, "builtin_state": state}

    # todo list
    inv = service.begin_tool_call(tool_call_id="t1",
                                  tool_id="manage_todo_list",
                                  parameters={"operation": "add",
                                              "label": "first"},
                                  context=ctx)
    r = service.invoke_tool(inv)
    check("todo add", "first" in r.content_text()
          and len(state.todo_list.list()) == 1)
    tid = state.todo_list.list()[0].id
    inv = service.begin_tool_call(tool_call_id="t2",
                                  tool_id="manage_todo_list",
                                  parameters={"operation": "markComplete",
                                              "id": tid},
                                  context=ctx)
    service.invoke_tool(inv)
    check("todo markComplete",
          state.todo_list.list()[0].status == "completed")

    # task_complete
    inv = service.begin_tool_call(tool_call_id="t3", tool_id="task_complete",
                                  parameters={"summary": "done!"}, context=ctx)
    service.invoke_tool(inv)
    check("task_complete state", state.task_completed == "done!")

    # askQuestions (headless provider answers)
    inv = service.begin_tool_call(
        tool_call_id="t4", tool_id="vscode_askQuestions",
        parameters={"questions": [{"header": "which?", "options": ["a"]}]},
        context=ctx)
    r = service.invoke_tool(inv)
    check("askQuestions answered", "User answers" in r.content_text()
          and len(state.elicitations) == 1)

    # reviewPlan
    inv = service.begin_tool_call(
        tool_call_id="t5", tool_id="vscode_reviewPlan",
        parameters={"title": "Plan A", "content": "do things"},
        context=ctx)
    r = service.invoke_tool(inv)
    check("reviewPlan card", state.plan_review is not None
          and state.plan_review.chosen_action == "approve"
          and "[PLAN REVIEW]" in r.content_text())

    # runSubagent depth limit
    inv = service.begin_tool_call(
        tool_call_id="t6", tool_id="runSubagent",
        parameters={"agent": "explore", "prompt": "go", "depth": 5},
        context=ctx)
    r = service.invoke_tool(inv)
    check("subagent depth limit enforced",
          "exceeds the maximum" in r.content_text())
    inv = service.begin_tool_call(
        tool_call_id="t7", tool_id="runSubagent",
        parameters={"agent": "explore", "prompt": "go", "depth": 1},
        context=ctx)
    r = service.invoke_tool(inv)
    check("subagent runs and wraps output",
          "Subagent output (explore)" in r.content_text()
          and "sub-result" in r.content_text())

    # vscode_get_confirmation headless
    inv = service.begin_tool_call(
        tool_call_id="t8", tool_id="vscode_get_confirmation",
        parameters={"title": "Sure?"}, context=ctx)
    inv.set_confirmation_messages(ToolConfirmationMessages(title="Sure?"))
    r = service.invoke_tool(inv)
    check("confirmation tool headless deny",
          "denied" in r.content_text().lower())


# ══════════════════════════════════════════════════════════════════════════════
# 8. Edit session
# ══════════════════════════════════════════════════════════════════════════════

def test_edit_session():
    print("— edit session")
    with tempfile.TemporaryDirectory() as tmp:
        file_path = Path(tmp) / "app.py"
        file_path.write_text("old content\n", encoding="utf-8")
        session = ChatEditingSession(workspace_root=tmp)

        session.create_snapshot("r1", [str(file_path)])
        streaming = session.start_streaming_edits(str(file_path), "r1")
        streaming.push_text(["new ", "content"], is_last=True)
        entry = session.get_entry(str(file_path))
        check("streaming edit applied to entry",
              entry is not None and entry.state == EntryState.Modified
              and entry.after == "new content")
        check("diff produced", "+new content" in entry.diff()
              or "new content" in entry.diff())
        check("edits in request", session.has_edits_in_request("r1"))

        session.reject(str(file_path))
        check("reject restores the file",
              file_path.read_text(encoding="utf-8") == "old content\n"
              and session.get_entry(str(file_path)).state
              == EntryState.Rejected)

        # accept flow on a second edit
        session.start_streaming_edits(str(file_path), "r2")
        streaming2 = session.start_streaming_edits(str(file_path), "r2")
        streaming2.push_text(["kept"], is_last=True)
        accepted = session.accept(str(file_path))
        check("accept marks Accepted",
              accepted == 1
              and session.get_entry(str(file_path)).state
              == EntryState.Accepted)

        # workspace edit batch
        applied = session.apply_workspace_edit(
            [{"uri": str(file_path), "newText": "batch edit\n"}], "r3")
        check("workspace edit applied", applied == 1
              and file_path.read_text(encoding="utf-8") == "batch edit\n")


# ══════════════════════════════════════════════════════════════════════════════
# 9. Prompt files
# ══════════════════════════════════════════════════════════════════════════════

def test_prompt_files():
    print("— prompt files / automatic instructions")
    parsed = parse_prompt_file(
        "---\ndescription: Refactor helper\ntools: write_file, replace_string\n"
        "---\nDo the refactor carefully.\n", uri="refactor.instructions.md")
    check("frontmatter parsed", parsed.header.description == "Refactor helper"
          and parsed.header.tools == ["write_file", "replace_string"]
          and "carefully" in parsed.body)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / ".instructions.md").write_text(
            "Always add tests.\n", encoding="utf-8")
        skill_dir = root / "skills" / "frontend"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            "---\nname: frontend\n"
            "description: frontend design interfaces\n---\nUse bold UI.\n",
            encoding="utf-8")
        instructions = compute_automatic_instructions(str(root))
        check("workspace instructions collected",
              "Always add tests" in instructions.content)
        matched = compute_automatic_instructions(
            str(root), prompt_text="design a frontend interface")
        check("skill keyword-matched", "Use bold UI" in matched.content)
        unmatched = compute_automatic_instructions(
            str(root), prompt_text="write a database migration")
        check("skill not matched for unrelated task",
              "Use bold UI" not in unmatched.content)


# ══════════════════════════════════════════════════════════════════════════════
# 10. Engine loop — full turn through the architecture
# ══════════════════════════════════════════════════════════════════════════════

def test_engine_tool_loop():
    print("— engine loop through the tools service")
    provider = FakeProvider([
        {"message": fake_msg(tool_calls=[
            _tool_call("c1", "manage_todo_list",
                       {"operation": "add", "label": "step one"})])},
        {"message": fake_msg(tool_calls=[
            _tool_call("c2", "task_complete", {"summary": "all good"})])},
    ])
    engine = make_engine(provider)
    events = list(engine.chat_stream("plan the work"))
    types = [e.type for e in events]
    check("todo + task_complete + done sequence",
          "todo" in types and "tool_result" in types and "done" in types)
    check("todo state populated", len(engine.builtin_state.todo_list.list()) == 1)
    check("task completed state", engine.builtin_state.task_completed == "all good")
    check("two sampling rounds", len(provider.calls) == 2)


def test_engine_unknown_agent():
    print("— engine @agent routing")
    provider = FakeProvider([{"message": fake_msg(text="hi")}])
    engine = make_engine(provider)
    events = list(engine.chat_stream("@no_such_agent do things"))
    check("unknown agent → error event",
          any(e.type == "error" and "no_such_agent" in (e.error or "")
              for e in events)
          and len(provider.calls) == 0)


def test_engine_steer_abort():
    print("— engine steer/abort")
    provider = FakeProvider([
        {"message": fake_msg(tool_calls=[
            _tool_call("c1", "manage_todo_list",
                       {"operation": "add", "label": "x"})])},
        {"message": fake_msg(text="after steer.")},
    ])
    engine = make_engine(provider)
    steered = []
    for event in engine.chat_stream("go"):
        if event.type == "tool_call" and not steered:
            steered.append(True)
            engine.steer("also do this")
    check("steering drained into history",
          any("also do this" in str(m.get("content", ""))
              for m in engine.messages))

    provider2 = FakeProvider([{"message": fake_msg(text="part one.")}])
    engine2 = make_engine(provider2)
    events2 = []
    for event in engine2.chat_stream("go"):
        events2.append(event)
        if event.type == "start":
            engine2.abort()
    check("abort interrupts the turn",
          any(e.type == "error" and "interrupted" in (e.error or "").lower()
              for e in events2))


# ══════════════════════════════════════════════════════════════════════════════

def main():
    print("=" * 70)
    print("Copilot chat integration suite (agents/copilot ↔ vscode-main)")
    print("=" * 70)
    test_request_parser()
    test_protocol()
    test_modes()
    test_agent_service()
    test_tools_service()
    test_confirmation_service()
    test_builtin_tools()
    test_edit_session()
    test_prompt_files()
    test_engine_tool_loop()
    test_engine_unknown_agent()
    test_engine_steer_abort()
    print("\n" + "=" * 70)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    print("=" * 70)
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
