# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tests/test_codex_workflow_loop.py — Codex workflow-control-loop port suite

Offline verification of the Rust → Python port in agents/codex/:

  1. Event/status model     — agent_status_from_event (agent/status.rs)
  2. Approval policy        — default_exec_approval_requirement (sandboxing.rs)
  3. ApprovalStore          — session grants + with_cached_approval
  4. InputQueue             — steering drain + mailbox delivery
  5. ToolRouter             — build/handle, respond-to-model, denials
  6. run_turn (full loop)   — engine tool loop, unknown-tool recovery,
                              mid-turn steering, retry loop, stop hooks,
                              pre/mid-turn compaction, abort
  7. Engine facade          — chat_stream contract, status, steer/abort

All model traffic uses FakeProvider — no network, no IPP registry.
Run:  python tests/test_codex_workflow_loop.py
"""

import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from agents.codex import (AgentStatus, ApprovalStore, AskForApproval,
                          CodexEngine, CompactionPhase, CompactionReason,
                          FileSystemSandboxKind, FileSystemSandboxPolicy,
                          GranularApprovalConfig, HookEvent, HookOutcome,
                          InputQueue, MailItem, PermissionProfile,
                          ReviewDecision, Session, SessionConfig, ToolRouter,
                          TurnAbortReason, TurnAbortedError, TurnContext,
                          run_turn)
from agents.codex.approvals import approval_key_for, with_cached_approval
from agents.codex.budget import TokenBudget
from agents.codex.context import CollaborationMode, ModelInfo
from agents.codex.events import (ErrorEvent, TurnAbortedEvent,
                                 TurnCompleteEvent, TurnStartedEvent,
                                 agent_status_from_event, is_final)
from agents.codex.policy import (ExecApprovalRequirement,
                                 default_exec_approval_requirement,
                                 parse_approval_policy)
from agents.codex.router import FunctionCallError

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
# Fake LLM provider — scripted sampling scenarios
# ══════════════════════════════════════════════════════════════════════════════

def _tool_call(tc_id, name, args):
    return SimpleNamespace(
        id=tc_id,
        function=SimpleNamespace(name=name, arguments=json.dumps(args)))


def fake_msg(text="", tool_calls=None, usage=(120, 40)):
    message = SimpleNamespace(
        content=text,
        tool_calls=tool_calls or None)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message)],
        usage=SimpleNamespace(prompt_tokens=usage[0],
                              completion_tokens=usage[1],
                              total_tokens=usage[0] + usage[1]))


class FakeProvider:
    """Scripted provider: each create_completion_stream pops a scenario.

    scenario := dict(yields=[(kind, data), ...], message=msg)
                or Exception (raised on call)
    """

    provider_id = "fake"
    model = "fake-model"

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

    def create_completion(self, messages, tools=None,
                          temperature=0.3, max_tokens=4096):
        return {"choices": [{"message": {"content": "compact-summary"}}]}


def make_session(provider, *, approval_policy=None, system_prompt="You are a test assistant.",
                 budget=None, max_tool_rounds=5, profile=PermissionProfile.FullTrust,
                 approval_handler=None, messages=None):
    session = Session(
        provider=provider,
        config=SessionConfig(
            approval_policy=approval_policy,
            permission_profile=profile),
        system_prompt=system_prompt,
        approval_handler=approval_handler,
        max_tool_rounds=max_tool_rounds,
    )
    if budget is not None:
        session.token_budget = budget
    for m in (messages or []):
        session.record_input(m)
    return session


def make_turn(session, mode="agent"):
    turn = TurnContext(
        model_info=ModelInfo(slug="fake-model", provider="fake"),
        approval_policy=session.approval_policy,
        collaboration_mode=CollaborationMode(),
        cwd=str(ROOT),
        sandbox_policy=FileSystemSandboxPolicy(),
        approvals=session.approvals,
    )
    turn.timing.begin_turn()
    session.turn = turn          # the session owns the active turn
    return turn


def run_turn_offline(session, turn, inputs, scenarios_attach=True):
    """Run run_turn synchronously with an event collector."""
    events = []
    emit = lambda ev: events.append(ev)  # noqa: E731
    session.set_event_sink(emit)
    last = run_turn(session, turn, inputs, emit)
    session.set_event_sink(None)
    return last, events


# ══════════════════════════════════════════════════════════════════════════════
# 1. Event / status model (agent/status.rs port)
# ══════════════════════════════════════════════════════════════════════════════

def test_event_status_model():
    print("— event / status model")
    check("TurnStarted → Running",
          agent_status_from_event(TurnStartedEvent(turn_id="t1"))
          == AgentStatus.Running)
    check("TurnComplete → Completed(msg)",
          agent_status_from_event(
              TurnCompleteEvent(turn_id="t1", last_agent_message="done"))
          == AgentStatus.Completed("done"))
    check("TurnAborted(Interrupted) → Interrupted",
          agent_status_from_event(
              TurnAbortedEvent(turn_id="t1",
                               reason=TurnAbortReason.Interrupted))
          == AgentStatus.Interrupted)
    check("TurnAborted(BudgetLimited) → Interrupted",
          agent_status_from_event(
              TurnAbortedEvent(turn_id="t1",
                               reason=TurnAbortReason.BudgetLimited))
          == AgentStatus.Interrupted)
    check("TurnAborted(ReviewEnded) → Errored",
          agent_status_from_event(
              TurnAbortedEvent(turn_id="t1",
                               reason=TurnAbortReason.ReviewEnded))
          == AgentStatus.Errored("review_ended"))
    check("Error → Errored",
          agent_status_from_event(ErrorEvent(message="boom"))
          == AgentStatus.Errored("boom"))
    check("is_final excludes Running/Interrupted/PendingInit",
          not is_final(AgentStatus.Running)
          and not is_final(AgentStatus.Interrupted)
          and not is_final(AgentStatus.PendingInit)
          and is_final(AgentStatus.Completed(None)))


# ══════════════════════════════════════════════════════════════════════════════
# 2. Approval policy decision table (sandboxing.rs port)
# ══════════════════════════════════════════════════════════════════════════════

def test_approval_policy_table():
    print("— approval policy decision table")
    U = FileSystemSandboxPolicy(kind=FileSystemSandboxKind.Unrestricted)
    R = FileSystemSandboxPolicy(kind=FileSystemSandboxKind.Restricted)

    check("Never × Unrestricted → Skip",
          default_exec_approval_requirement(AskForApproval.Never, U).is_skip)
    check("Never × Restricted → Skip",
          default_exec_approval_requirement(AskForApproval.Never, R).is_skip)
    check("OnRequest × Unrestricted → Skip",
          default_exec_approval_requirement(AskForApproval.OnRequest, U).is_skip)
    check("OnRequest × Restricted → NeedsApproval",
          default_exec_approval_requirement(AskForApproval.OnRequest, R)
          .needs_approval)
    check("UnlessTrusted × Unrestricted → NeedsApproval",
          default_exec_approval_requirement(AskForApproval.UnlessTrusted, U)
          .needs_approval)
    check("UnlessTrusted × Restricted → NeedsApproval",
          default_exec_approval_requirement(AskForApproval.UnlessTrusted, R)
          .needs_approval)

    gran_allow = (AskForApproval.Granular,
                  GranularApprovalConfig(sandbox_approval=True))
    gran_deny = (AskForApproval.Granular,
                 GranularApprovalConfig(sandbox_approval=False))
    check("Granular(allow) × Unrestricted → Skip",
          default_exec_approval_requirement(gran_allow, U).is_skip)
    check("Granular(allow) × Restricted → NeedsApproval",
          default_exec_approval_requirement(gran_allow, R).needs_approval)
    check("Granular(deny) × Restricted → Forbidden",
          default_exec_approval_requirement(gran_deny, R).is_forbidden)
    check("parse_approval_policy('untrusted')",
          parse_approval_policy("untrusted") == AskForApproval.UnlessTrusted)
    check("parse_approval_policy default = OnRequest",
          parse_approval_policy(None) == AskForApproval.OnRequest)


# ══════════════════════════════════════════════════════════════════════════════
# 3. ApprovalStore + with_cached_approval
# ══════════════════════════════════════════════════════════════════════════════

def test_approval_store():
    print("— ApprovalStore / with_cached_approval")
    store = ApprovalStore()
    key = approval_key_for("shell_command", {"command": "git status", "cwd": "."})
    check("empty store misses", store.get(key) is None)
    store.put(key, ReviewDecision.ApprovedForSession)
    check("session grant hit (structural equality)",
          store.get(approval_key_for("shell_command",
                                     {"command": "git status",
                                      "cwd": "."}))
          == ReviewDecision.ApprovedForSession)

    calls = []
    store2 = ApprovalStore()
    k1 = approval_key_for("apply_patch", {"paths": ["a.py", "b.py"]})

    def fetch():
        calls.append(1)
        return ReviewDecision.ApprovedForSession

    d1 = with_cached_approval(store2, "apply_patch", [k1], fetch)
    d2 = with_cached_approval(store2, "apply_patch", [k1], fetch)
    check("first call fetches; second uses session grant",
          d1 == d2 == ReviewDecision.ApprovedForSession and len(calls) == 1)

    # subset key reuse (Rust: each key stored individually)
    k_subset = approval_key_for("apply_patch", {"paths": ["a.py"]})
    calls2 = []
    d3 = with_cached_approval(store2, "apply_patch", [k_subset],
                              lambda: (calls2.append(1),
                                       ReviewDecision.Denied)[1])
    check("structurally-different key is a miss (fetch runs)",
          d3 == ReviewDecision.Denied and len(calls2) == 1)


# ══════════════════════════════════════════════════════════════════════════════
# 4. InputQueue (input_queue.rs port)
# ══════════════════════════════════════════════════════════════════════════════

def test_input_queue():
    print("— InputQueue")
    q = InputQueue()
    q.submit_user_message("steer 1")
    q.submit_user_message("steer 2")
    check("has_pending_input after submit", q.has_pending_input())
    drained = q.get_pending_input()
    check("get_pending_input drains all steer",
          len(drained) == 2 and not q.has_pending_input())

    # mailbox delivery only when accepted
    q.submit(MailItem(sender="sub-1", content="done"), mailbox=True)
    check("mailbox visible but NOT delivered without acceptance",
          q.has_pending_mailbox_items() and not q.has_pending_input())
    q.accept_mailbox_delivery_for_current_turn()
    check("mailbox delivered once accepted",
          q.has_pending_input()
          and len(q.get_pending_input()) == 1
          and not q.has_pending_mailbox_items())

    q.submit_user_message("stale")
    q.clear_pending()
    check("clear_pending drops buffered turn input",
          not q.has_pending_input())


# ══════════════════════════════════════════════════════════════════════════════
# 5. ToolRouter (router.rs + stream_events_utils.rs port)
# ══════════════════════════════════════════════════════════════════════════════

def test_tool_router():
    print("— ToolRouter")
    provider = FakeProvider([])
    session = make_session(provider)
    turn = make_turn(session)
    session.turn = turn
    router = ToolRouter.from_context(session, None)

    call = router.build_tool_call(
        {"name": "shell_command",
         "arguments": json.dumps({"command": "git status"}),
         "call_id": "c1"})
    check("build_tool_call parses known tool",
          call.tool_name == "shell_command"
          and call.payload == {"command": "git status"})

    try:
        router.build_tool_call({"name": "no_such_tool", "arguments": "{}"})
        check("unknown tool → RespondToModel", False)
    except FunctionCallError as fe:
        check("unknown tool → RespondToModel",
              fe.kind == "respond_to_model" and "no_such_tool" in fe.message)

    # FullTrust default: executes without prompting
    executed = []
    exec_router = ToolRouter(session, tool_definitions=router.tool_definitions(),
                             execute=lambda n, a: executed.append(n) or "ok")
    result = exec_router.handle_tool_call(call)
    check("unrestricted FS executes without approval",
          result.needs_follow_up and executed == ["shell_command"]
          and not result.output.denied)

    # Restricted FS + OnRequest, no handler → headless denial
    session2 = make_session(provider,
                            profile=PermissionProfile.ReadOnly)
    turn2 = make_turn(session2)
    turn2.sandbox_policy = FileSystemSandboxPolicy(
        kind=FileSystemSandboxKind.Restricted)
    session2.turn = turn2
    executed2 = []
    router2 = ToolRouter(session2, tool_definitions=router.tool_definitions(),
                         execute=lambda n, a: executed2.append(n) or "ok")
    result2 = router2.handle_tool_call(call)
    check("restricted FS without handler → denied output",
          result2.output is not None and result2.output.denied
          and "[DENIED]" in result2.output.content
          and not executed2)

    # Session grant via handler
    session3 = make_session(provider)
    turn3 = make_turn(session3)
    session3.turn = turn3
    handler_calls = []

    def handler(event, key=None):
        handler_calls.append(event.tool_name)
        return ReviewDecision.ApprovedForSession

    session3.approval_handler = handler
    router3 = ToolRouter(session3, tool_definitions=router.tool_definitions(),
                         execute=lambda n, a: "ok")
    r1 = router3.handle_tool_call(call)
    r2 = router3.handle_tool_call(call)
    check("approve-for-session caches; handler called once",
          len(handler_calls) == 1
          and not r1.output.denied and not r2.output.denied)


# ══════════════════════════════════════════════════════════════════════════════
# 6. run_turn — the full workflow control loop (session/turn.rs port)
# ══════════════════════════════════════════════════════════════════════════════

def _scenario(message=None, yields=None):
    return {"yields": list(yields or []), "message": message}


def test_run_turn_tool_loop():
    print("— run_turn: tool loop + completion")
    provider = FakeProvider([
        _scenario(fake_msg(tool_calls=[
            _tool_call("c1", "current_time", {})])),
        _scenario(fake_msg(text="All done.")),
    ])
    session = make_session(provider)
    turn = make_turn(session)
    last, events = run_turn_offline(session, turn,
                                    [{"role": "user", "content": "what time?"}])
    types = [e.type for e in events]
    check("turn completed with final message", last == "All done.")
    check("event sequence has tool_call + tool_result + done",
          "tool_call" in types and "tool_result" in types
          and "done" in types)
    check("tool recorded in history",
          any(m.get("role") == "tool" and m.get("tool_call_id") == "c1"
              for m in session.messages))
    check("status Completed",
          session.status == AgentStatus.Completed("All done."))
    check("two sampling requests (one per model round)", len(provider.calls) == 2)


def test_run_turn_unknown_tool_recovery():
    print("— run_turn: unknown tool → respond-to-model recovery")
    provider = FakeProvider([
        _scenario(fake_msg(tool_calls=[
            _tool_call("c1", "not_a_tool", {})])),
        _scenario(fake_msg(text="Corrected.")),
    ])
    session = make_session(provider)
    turn = make_turn(session)
    last, events = run_turn_offline(session, turn,
                                    [{"role": "user", "content": "go"}])
    check("recovers and completes", last == "Corrected.")
    tool_msgs = [m for m in session.messages if m.get("role") == "tool"]
    check("model received the unknown-tool error as tool output",
          len(tool_msgs) == 1 and "not_a_tool" in tool_msgs[0]["content"])


def test_run_turn_midturn_steering():
    print("— run_turn: mid-turn steering drained between samplings")
    provider = FakeProvider([
        _scenario(fake_msg(tool_calls=[
            _tool_call("c1", "current_time", {})])),
        _scenario(fake_msg(text="First part.")),
        _scenario(fake_msg(text="After steer.")),
    ])
    session = make_session(provider)
    turn = make_turn(session)
    events = []
    emitted = []

    def emit(ev):
        events.append(ev)
        if ev.type == "tool_call" and not emitted:
            emitted.append(True)
            session.steer("also check the date")

    session.set_event_sink(emit)
    last = run_turn(session, turn, [{"role": "user", "content": "go"}], emit)
    session.set_event_sink(None)

    check("steered input recorded into history",
          any("also check the date" in str(m.get("content", ""))
              for m in session.messages))
    # Steering is drained at the top of the NEXT loop iteration, so the
    # steer rides the model's follow-up round — 2 samplings total.
    check("steer drained before the follow-up sampling (2 rounds)",
          len(provider.calls) == 2)
    check("final text answers the steer", last == "First part.")
    check("completed normally after steering",
          session.status == AgentStatus.Completed("First part."))


def test_run_turn_retry_loop():
    print("— run_turn: retryable stream error → retry with backoff")
    from agents.codex.events import ResponseStreamError
    provider = FakeProvider([
        ResponseStreamError("stream closed before response.completed"),
        _scenario(fake_msg(text="Recovered.")),
    ])
    session = make_session(provider)
    turn = make_turn(session)
    last, events = run_turn_offline(session, turn,
                                    [{"role": "user", "content": "go"}])
    check("retry succeeded", last == "Recovered.")
    check("retry counter recorded", turn.timing.sampling_retries == 1)
    check("retry reminder event emitted",
          any(e.type == "reminder" and "Retrying" in (e.content or "")
              for e in events))


def test_run_turn_stop_hook_block():
    print("— run_turn: stop hook blocks completion with continuation")
    provider = FakeProvider([
        _scenario(fake_msg(text="First answer.")),
        _scenario(fake_msg(text="Revised answer.")),
    ])
    session = make_session(provider)
    turn = make_turn(session)
    calls = []

    def stop_hook(event, ctx):
        calls.append(event)
        if len(calls) == 1:
            return HookOutcome(should_block=True,
                               continuation_fragments=[
                                   "Double-check your work."])
        return HookOutcome()

    session.hooks.register(HookEvent.Stop, stop_hook)
    last, events = run_turn_offline(session, turn,
                                    [{"role": "user", "content": "go"}])
    check("stop hook re-sampled once", len(provider.calls) == 2)
    check("hook prompt recorded into history",
          any("Double-check your work." in str(m.get("content", ""))
              for m in session.messages))
    check("final message from the continuation round",
          last == "Revised answer.")


def test_run_turn_compaction():
    print("— run_turn: pre-turn + mid-turn compaction")
    provider = FakeProvider([
        _scenario(fake_msg(text="Compacted answer.")),
    ])
    # Tiny budget: 1 long message exceeds the auto-compact scope limit
    budget = TokenBudget(full_context_window=100_000,
                         auto_compact_scope_limit=2_000,
                         max_output_tokens=4_096)
    long_text = "x" * 20_000  # ≈ 5k tokens
    session = make_session(provider, budget=budget)
    session.record_input({"role": "system", "content": "sys"})
    for i in range(16):
        session.record_input({"role": "user", "content": long_text})
        session.record_input({"role": "assistant", "content": long_text})
    turn = make_turn(session)
    before = len(session.messages)
    last, events = run_turn_offline(session, turn,
                                    [{"role": "user", "content": "go"}])
    compact_events = [e for e in events if e.type == "compaction"]
    check("turn completes", last == "Compacted answer.")
    check("history shrank", len(session.messages) < before)
    check("compaction event emitted",
          len(compact_events) >= 1)
    check("compaction phase recorded (pre_turn or mid_turn)",
          any(e.phase in ("pre_turn", "mid_turn") for e in compact_events))


def test_run_turn_abort():
    print("— run_turn: abort → TurnAborted → Interrupted")
    def slow_scenario():
        def gen():
            while True:
                yield "text", "working…"
                time.sleep(0.05)
        return gen()

    class SlowProvider(FakeProvider):
        def create_completion_stream(self, messages, tools=None,
                                     temperature=0.3, max_tokens=4096):
            self.calls.append(1)
            return slow_scenario()

    provider = SlowProvider([])
    session = make_session(provider)
    turn = make_turn(session)
    events = []
    abort_done = []

    def emit(ev):
        events.append(ev)
        if not abort_done and ev.type == "text":
            abort_done.append(True)
            session.abort(TurnAbortReason.Interrupted)

    session.set_event_sink(emit)
    try:
        run_turn(session, turn, [{"role": "user", "content": "go"}], emit)
        check("aborted turn raised TurnAbortedError", False)
    except TurnAbortedError as e:
        check("aborted turn raised TurnAbortedError",
              e.reason == TurnAbortReason.Interrupted)
    session.set_event_sink(None)
    check("turn aborted flag set", turn.cancellation.is_cancelled)


# ══════════════════════════════════════════════════════════════════════════════
# 7. Engine facade
# ══════════════════════════════════════════════════════════════════════════════

def test_engine_facade():
    print("— engine facade (chat_stream contract)")
    provider = FakeProvider([
        _scenario(fake_msg(tool_calls=[
            _tool_call("c1", "current_time", {})])),
        _scenario(fake_msg(text="Engine done.")),
    ])
    engine = CodexEngine(model=None, provider=provider)
    events = [e for e in engine.chat_stream("hello")]
    types = [e.type for e in events]
    check("start + tool events + done emitted",
          types[0] == "start" and "tool_call" in types
          and "tool_result" in types and types[-1] == "turn_diff")
    check("status Completed", engine.status == AgentStatus.Completed("Engine done."))
    check("token accounting", engine.total_tokens_used > 0)
    check("system prompt seeded", engine.messages[0]["role"] == "system")
    check("turn_diff event carries payload",
          events[-1].type == "turn_diff" and isinstance(events[-1].files, list))
    engine.reset()
    check("reset clears history and status",
          not engine.messages
          and engine.status == AgentStatus.PendingInit)


# ══════════════════════════════════════════════════════════════════════════════

def main():
    print("=" * 70)
    print("Codex workflow-control-loop port suite (agents/codex)")
    print("=" * 70)
    test_event_status_model()
    test_approval_policy_table()
    test_approval_store()
    test_input_queue()
    test_tool_router()
    test_run_turn_tool_loop()
    test_run_turn_unknown_tool_recovery()
    test_run_turn_midturn_steering()
    test_run_turn_retry_loop()
    test_run_turn_stop_hook_block()
    test_run_turn_compaction()
    test_run_turn_abort()
    test_engine_facade()
    print("\n" + "=" * 70)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    print("=" * 70)
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
