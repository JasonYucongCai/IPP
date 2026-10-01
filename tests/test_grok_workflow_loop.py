# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tests/test_grok_workflow_loop.py — Grok workflow suite (grok-build-main port)

Offline verification of the grok-build architecture port in agents/grok/:

  1. Token estimation    — bytes/4 + usage_percentage + 85% gate
  2. Circuit breaker     — sliding window with min samples
  3. InputPolicy / delivery — authority classification + envelopes
  4. Interjections       — <user_query> framing, truncation, FIFO
  5. Chat state          — prompt_index, snapshot/restore, rewind,
                           repair_history, prune_old_tool_results
  6. Tool runtime        — caps, same-file locks, parallel execution
  7. Sampling            — TransientRetryState bounds, DoomLoopDetector
  8. Session events      — events.jsonl event types
  9. Memory files        — workspace slug/hash, observations, search
  10. Hunk tracker       — record/accept/reject
  11. Session persistence— replay + summary + active sessions
  12. Full-replace compaction — select_turns_to_compact, degenerate
      guards, segment archive, two-pass prefire
  13. Hooks              — Prompt gate, Stop gate, JSON protocol
  14. Engine loop        — turn with tools, steer interjection, abort

All model traffic uses FakeProvider — no network, no IPP registry.
Run:  python tests/test_grok_workflow_loop.py
"""

import json
import sys
import tempfile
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

from agents.grok import (ActiveSessions, AgentMode, ChatState, CircuitBreaker,
                         CircuitState, DoomLoopDetector, EventTracker,
                         HunkTracker, HunkState, InterjectionBuffer,
                         InputPolicy, InputAuthority, Operation, OperationSet,
                         SessionStore, SyntheticReason, TransientRetryState,
                         TurnPhase, WorkspaceMemory, cap_tool_output,
                         estimate_history_tokens, estimate_tokens,
                         exceeds_threshold, usage_percentage,
                         select_turns_to_compact, is_degenerate_summary,
                         SegmentArchive, CompactionDetail,
                         append_reminder_block, render_segment_to_markdown,
                         apply_full_replace_compaction, GrokEngine,
                         create_engine, run_tool_calls)
from agents.grok.chat_state import ChatStateSnapshot
from agents.grok.input_policy import (DeliveryEnvelope, Principal,
                                      SyntheticUserMessage)
from agents.grok.interjections import frame_interjection
from agents.grok.sampling import TransientRetryState as Retry
from agents.grok.hooks import HookDispatcher, HookDecision, HookEvent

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
# Fake provider / bridge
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

    def create_completion(self, messages, tools=None,
                          temperature=0.3, max_tokens=4096):
        return {"choices": [{"message": {"content": "compact-summary"}}]}


class FakeBridge:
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

    def get_stats(self):
        return {"calls": len(self.calls)}

    async def call(self, tool_name, args, ctx, model_id=""):
        self.calls.append((tool_name, args))
        return self.results.get(tool_name, f"result-of-{tool_name}")


def make_engine(provider, *, mode=AgentMode.AGENT, workspace_root="",
                autopilot=False, bridge=None):
    engine = GrokEngine(mode=mode, workspace_root=workspace_root,
                        autopilot=autopilot)
    engine._llm_provider = provider
    if bridge is not None:
        engine._tool_bridge = bridge
    return engine


# ══════════════════════════════════════════════════════════════════════════════
# 1. Token estimation
# ══════════════════════════════════════════════════════════════════════════════

def test_token_estimation():
    print("— token estimation")
    check("bytes/4 heuristic", estimate_tokens("x" * 4000) == 1000)
    check("usage_percentage",
          abs(usage_percentage(500, 1000) - 0.5) < 1e-9)
    check("85% gate", exceeds_threshold(860, 1000, 85.0)
          and not exceeds_threshold(840, 1000, 85.0))
    check("history estimate counts overhead",
          estimate_history_tokens(
              [{"role": "user", "content": "hello"}]) > 1)


# ══════════════════════════════════════════════════════════════════════════════
# 2. Circuit breaker
# ══════════════════════════════════════════════════════════════════════════════

def test_circuit_breaker():
    print("— circuit breaker")
    breaker = CircuitBreaker(threshold=0.5, min_samples=4,
                             window_seconds=60, recovery_seconds=1)
    check("starts closed", breaker.state == CircuitState.Closed
          and breaker.allow_request())
    from agents.grok.circuit_breaker import Outcome
    for i in range(8):
        breaker.record(Outcome.Error if i % 2 == 0 else Outcome.Success)
    check("trips after threshold + min samples",
          breaker.state == CircuitState.Open
          and not breaker.allow_request())
    time.sleep(1.1)
    check("half-open after recovery window", breaker.allow_request())
    breaker.reset()
    check("reset closes", breaker.state == CircuitState.Closed)


# ══════════════════════════════════════════════════════════════════════════════
# 3. InputPolicy / delivery
# ══════════════════════════════════════════════════════════════════════════════

def test_input_policy():
    print("— input policy / delivery")
    human = InputPolicy.human_prompt()
    interjection = InputPolicy.interjection()
    check("human prompt classification",
          human.authority == InputAuthority.HumanIntent
          and human.turn_boundary.value == "conversational")
    check("interjection is mid-turn",
          interjection.turn_boundary.value == "mid_turn")
    check("runtime ephemera hidden",
          InputPolicy.runtime_ephemera().queue.value == "hidden")

    allowed = OperationSet(Operation.Queue, Operation.Steer)
    envelope = DeliveryEnvelope(source=Principal.Human,
                                operation=Operation.Interject,
                                content="steer me")
    check("authorize rejects unsupported operations",
          envelope.authorize(allowed) is None)
    envelope2 = DeliveryEnvelope(source=Principal.Human,
                                 operation=Operation.Queue,
                                 content="queue me")
    check("authorize permits supported operations",
          envelope2.authorize(allowed) == "queue me")

    synthetic = SyntheticUserMessage(
        content="remember this", reason=SyntheticReason.AutoContinue)
    check("synthetic message tags reason",
          synthetic.to_dict()["synthetic_reason"] == "auto_continue")


# ══════════════════════════════════════════════════════════════════════════════
# 4. Interjections
# ══════════════════════════════════════════════════════════════════════════════

def test_interjections():
    print("— interjections")
    buffer = InterjectionBuffer()
    buffer.push("also check the tests")
    buffer.push("and run the linter")
    drained = buffer.drain()
    check("FIFO drain", len(drained) == 2 and buffer.is_empty()
          and "also check the tests" in drained[0])
    check("user_query envelope", "<user_query>" in drained[0]
          and "The user sent a message while you were working:"
          in drained[0])
    long_text = "x" * 30_000
    framed = frame_interjection(long_text)
    check("large prompt truncation", "truncated" in framed
          and len(framed) < 26_000)


# ══════════════════════════════════════════════════════════════════════════════
# 5. Chat state
# ══════════════════════════════════════════════════════════════════════════════

def test_chat_state():
    print("— chat state")
    state = ChatState()
    state.push_user("first prompt")
    check("prompt_index incremented", state.prompt_index == 1)
    state.push_assistant("answer")
    state.push_user("second prompt")
    check("prompt_index per turn", state.prompt_index == 2)

    # snapshot / restore (fork/rewind)
    snap = state.snapshot()
    state.push_assistant("more")
    state.restore(snap)
    check("restore reverts to snapshot", len(state.messages()) == 3)

    # rewind to a prompt boundary
    state.push_assistant("after second")
    state.push_user("third prompt")
    state.push_assistant("after third")
    check("rewind to prompt 2", state.rewind_to_prompt(2)
          and len(state.messages()) == 3)

    # repair_history: dangling tool call gets a synthetic result
    state2 = ChatState()
    state2.push_assistant("using tools", tool_calls=[
        {"id": "c1", "type": "function",
         "function": {"name": "t", "arguments": "{}"}}])
    state2.push_assistant("orphan after")
    repaired = state2.repair_history()
    check("dangling tool call repaired",
          repaired == 1
          and any(m.get("role") == "tool"
                  and m.get("tool_call_id") == "c1"
                  for m in state2.messages()))

    # prune: old tool results cleared/trimmed
    state3 = ChatState()
    for i in range(12):
        state3.push_user(f"prompt {i}")
        state3.push_assistant("a")
        state3.push_tool_result(f"t{i}", "x" * 5000)
    pruned = state3.prune_old_tool_results()
    check("prune trims old tool results", pruned > 0
          and any("[old tool result cleared]" in m["content"]
                  for m in state3.messages()))

    # turn capture
    state4 = ChatState()
    state4.begin_turn_capture()
    state4.push_user("during turn")
    captured = state4.take_turn_messages()
    state4.end_turn_capture()
    check("turn capture", len(captured) == 1
          and not state4.turn_in_flight)


# ══════════════════════════════════════════════════════════════════════════════
# 6. Tool runtime
# ══════════════════════════════════════════════════════════════════════════════

def test_tool_runtime():
    print("— tool runtime")
    check("cap by chars",
          len(cap_tool_output("x" * 50_000)) <= 21_000)
    long_bytes = "é" * 30_000
    check("cap by bytes", len(cap_tool_output(long_bytes).encode("utf-8"))
          <= 40_000 + 200)

    # same-file serialization: parallel calls on the same path run
    # sequentially; different paths run concurrently. The runtime
    # (run_tool_calls) holds the per-path lock around each call.
    order = []

    def slow_execute(call):
        order.append(call["call_id"])
        time.sleep(0.05)
        return call["call_id"]

    calls = [{"call_id": f"c{i}", "name": "write_file",
              "args": {"path": "a.py"}} for i in range(4)]
    t0 = time.time()
    results = run_tool_calls(calls, slow_execute, parallel=True)
    elapsed = time.time() - t0
    check("same-file calls serialized (all on one path take ~4×sleep)",
          elapsed >= 0.15 and results == [f"c{i}" for i in range(4)])

    order.clear()
    calls2 = [{"call_id": f"d{i}", "name": "write_file",
               "args": {"path": f"f{i}.py"}} for i in range(4)]
    t0 = time.time()
    run_tool_calls(calls2, slow_execute, parallel=True)
    elapsed2 = time.time() - t0
    check("different paths run concurrently", elapsed2 < 0.15)


# ══════════════════════════════════════════════════════════════════════════════
# 7. Sampling retry + doom loop
# ══════════════════════════════════════════════════════════════════════════════

def test_sampling():
    print("— sampling retry + doom loop")
    retry = TransientRetryState(max_per_step=3, max_per_prompt=10)
    check("retries allowed within bounds",
          retry.allow_retry() and retry.allow_retry() and retry.allow_retry())
    check("step cap enforced", not retry.allow_retry())
    retry.reset_step()
    check("step reset reopens", retry.allow_retry())
    backoff = retry.backoff_seconds()
    check("backoff in sequence range", 1.0 <= backoff <= 30.0 * 1.25)

    doom = DoomLoopDetector(threshold=2)
    doom.record("same response", None)
    doomed = doom.record("same response", None)
    check("repetition trips doom loop", doomed and doom.is_doomed)
    check("recovery prompt framed",
          "<system-reminder>" in doom.recovery_prompt())
    doom.reset()
    doom.record("a", None)
    doom.record("b", None)
    check("variation resets the streak", not doom.is_doomed
          and doom.streak == 1)


# ══════════════════════════════════════════════════════════════════════════════
# 8. Session events
# ══════════════════════════════════════════════════════════════════════════════

def test_session_events():
    print("— session events")
    with tempfile.TemporaryDirectory() as tmp:
        tracker = EventTracker(session_id="s1", events_dir=tmp)
        tracker.turn_started(model_id="m1")
        tracker.phase_changed(TurnPhase.StreamingText)
        tracker.phase_changed(TurnPhase.StreamingText)   # dedup
        tracker.first_token()
        tracker.first_token()                             # dedup
        tracker.tool_started("read_file", "c1")
        tracker.tool_completed("read_file", call_id="c1")
        tracker.permission_requested("shell")
        tracker.permission_resolved("approved")
        tracker.turn_ended(outcome="completed")
        check("events written", tracker.writer.count == 8)
        lines = Path(tracker.writer.path).read_text(
            encoding="utf-8").splitlines()
        kinds = [json.loads(l)["event"]["type"] for l in lines]
        check("event kinds", "TurnStarted" in kinds
              and "PhaseChanged" in kinds and "FirstToken" in kinds
              and "ToolCompleted" in kinds and "PermissionResolved" in kinds)


# ══════════════════════════════════════════════════════════════════════════════
# 9. Memory files
# ══════════════════════════════════════════════════════════════════════════════

def test_memory_files():
    print("— memory files")
    with tempfile.TemporaryDirectory() as tmp:
        cwd = str(Path(tmp) / "my-project")
        Path(cwd).mkdir()
        memory = WorkspaceMemory(cwd, grok_home=tmp)
        memory.append_observation("The API uses port 8080")
        memory.append_observation("Tests run via pytest")
        memory.append_observation("global note", global_=True)
        check("workspace memory file created", memory.path.is_file())
        check("memory context framed",
              "<memory-context>" in memory.memory_context()
              and "port 8080" in memory.memory_context())
        results = memory.search("port")
        check("keyword search", any("8080" in r["line"]
                                    for r in results))
        check("global memory separate",
              "global note" in memory.read_global()
              and "global note" not in memory.read())


# ══════════════════════════════════════════════════════════════════════════════
# 10. Hunk tracker
# ══════════════════════════════════════════════════════════════════════════════

def test_hunk_tracker():
    print("— hunk tracker")
    tracker = HunkTracker()
    entry = tracker.record_agent_write("a.py", "old\n", "new\n")
    check("hunk recorded", tracker.summary()["total"] == 1
          and "+new" in entry.diff())
    tracker.accept(entry.hunk_id)
    check("accept flips state",
          tracker.get_all_hunks()[0].state == HunkState.Accepted)
    entry2 = tracker.record_agent_write("b.py", "x\n", "y\n")
    tracker.reject(entry2.hunk_id)
    check("reject flips state",
          tracker.get_all_hunks()[1].state == HunkState.Rejected)
    check("summary counts", tracker.summary()["accepted"] == 1
          and tracker.summary()["rejected"] == 1
          and tracker.summary()["pending"] == 0)


# ══════════════════════════════════════════════════════════════════════════════
# 11. Session persistence
# ══════════════════════════════════════════════════════════════════════════════

def test_session_persistence():
    print("— session persistence")
    with tempfile.TemporaryDirectory() as tmp:
        store = SessionStore(session_id="s1", sessions_dir=tmp)
        store.append_message({"role": "user", "content": "hello"})
        store.append_message({"role": "assistant", "content": "hi"})
        check("chat_history appended", store.message_count() == 2)
        replay = store.replay()
        check("replay round-trip", [m["content"] for m in replay]
              == ["hello", "hi"])
        store.write_summary(last_message="hi", total_tokens=100)
        check("summary written",
              store.read_summary().get("last_agent_message") == "hi")

        active = ActiveSessions(grok_home=tmp)
        active.register("s1", cwd=tmp, pid=999999)
        check("active session registered",
              len(active.list_active()) == 1)
        crashed = active.collect_crashed()
        check("dead pid collected as crashed",
              any(s["session_id"] == "s1" for s in crashed))
        active.unregister("s1")
        check("unregister removes", len(active.list_active()) == 0)


# ══════════════════════════════════════════════════════════════════════════════
# 12. Full-replace compaction
# ══════════════════════════════════════════════════════════════════════════════

def test_compaction_full():
    print("— full-replace compaction")
    messages = []
    for i in range(30):
        messages.append({"role": "user", "content": f"task {i}"})
        messages.append({"role": "assistant", "content": f"work {i}",
                         "tool_calls": [
                             {"id": f"t{i}", "type": "function",
                              "function": {"name": "write_file",
                                           "arguments": "{}"}}]})
        messages.append({"role": "tool", "tool_call_id": f"t{i}",
                         "content": "done"})

    split = select_turns_to_compact(messages, keep_tail_tokens=20)
    check("tool-pair-safe split",
          split > 0 and split < len(messages)
          and messages[split - 1].get("role") != "assistant")

    check("degenerate summary guard",
          is_degenerate_summary("", 1000,
                                SimpleNamespace(degenerate_min_chars=20,
                                                degenerate_max_ratio=0.01))
          and not is_degenerate_summary(
              "a full summary " * 10, 1000,
              SimpleNamespace(degenerate_min_chars=20,
                              degenerate_max_ratio=0.01)))

    with tempfile.TemporaryDirectory() as tmp:
        archive = SegmentArchive(archive_dir=tmp)
        filename = archive.write_segment(messages[:10], keywords="test")
        check("segment archived + indexed",
              filename == "segment_001.md"
              and "segment_001.md" in
              (archive.dir / "INDEX.md").read_text(encoding="utf-8"))
        check("segment markdown renders roles",
              "## Human" in render_segment_to_markdown(
                  messages[:4], CompactionDetail.Balanced))

    # LLM summarization with a fake provider
    class FakeLLM:
        def create_completion(self, messages, tools=None,
                              temperature=0.3, max_tokens=4096):
            return {"choices": [{"message": {
                "content": "Summary: built 30 files."}}]}

    compacted, summary = apply_full_replace_compaction(
        messages, FakeLLM(), keep_tail_messages=6)
    check("full-replace compacts", summary == "Summary: built 30 files."
          and len(compacted) < len(messages)
          and compacted[0]["role"] == "system")

    # reminder block
    out = append_reminder_block(messages[:2], "stay on task")
    check("reminder block appended",
          "<system-reminder>" in out[-1]["content"])


# ══════════════════════════════════════════════════════════════════════════════
# 13. Hooks — prompt gate + stop gate + JSON protocol
# ══════════════════════════════════════════════════════════════════════════════

def test_hook_gates():
    print("— hook gates")
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp)
        hooks_dir = workspace / ".grok" / "hooks"
        hooks_dir.mkdir(parents=True)
        block_hook = workspace / "block.py"
        block_hook.write_text(
            "import json, sys\n"
            "json.load(sys.stdin)\n"
            "print(json.dumps({'decision': 'block',\n"
            "                 'reason': 'refine the prompt'}))\n"
            "sys.exit(2)\n", encoding="utf-8")
        (hooks_dir / "hooks.json").write_text(json.dumps([
            {"event": "UserPromptSubmit",
             "command": f'"{sys.executable}" "{block_hook}"'},
        ]), encoding="utf-8")

        dispatcher = HookDispatcher(str(workspace))
        dispatcher.load()
        result = dispatcher.dispatch_prompt("do the thing")
        check("prompt gate blocks with reason",
              result.decision == HookDecision.DENY
              and result.block_reason == "refine the prompt")

    with tempfile.TemporaryDirectory() as tmp2:
        workspace2 = Path(tmp2)
        hooks_dir2 = workspace2 / ".grok" / "hooks"
        hooks_dir2.mkdir(parents=True)
        stop_hook = workspace2 / "stop.py"
        stop_hook.write_text(
            "import json, sys\n"
            "json.load(sys.stdin)\n"
            "print(json.dumps({'decision': 'block',\n"
            "                 'reason': 'Double-check your work.'}))\n",
            encoding="utf-8")
        (hooks_dir2 / "hooks.json").write_text(json.dumps([
            {"event": "Stop",
             "command": f'"{sys.executable}" "{stop_hook}"'},
        ]), encoding="utf-8")
        dispatcher2 = HookDispatcher(str(workspace2))
        dispatcher2.load()
        result2 = dispatcher2.dispatch_stop(
            extra={"final_response": "done"})
        check("stop gate blocks with continuation reason",
              result2.decision == HookDecision.DENY
              and result2.block_reason == "Double-check your work.")


# ══════════════════════════════════════════════════════════════════════════════
# 14. Engine loop
# ══════════════════════════════════════════════════════════════════════════════

def test_engine_tool_loop():
    print("— engine loop through the grok architecture")
    provider = FakeProvider([
        {"message": fake_msg(tool_calls=[
            _tool_call("c1", "fake_tool", {})])},
        {"message": fake_msg(text="All done.")},
    ])
    engine = make_engine(provider, bridge=FakeBridge())
    events = list(engine.chat_stream("do the thing"))
    types = [e.type for e in events]
    check("start/tool_call/tool_result/done sequence",
          "start" in types and "tool_call" in types
          and "tool_result" in types and "done" in types)
    check("tool recorded in chat state",
          any(m.get("role") == "tool" and m.get("tool_call_id") == "c1"
              for m in engine.messages))
    check("session events written", engine.events.writer.count > 0)
    check("prompt_index advanced", engine.chat_state.prompt_index >= 1)


def test_engine_interjection_steer():
    print("— engine interjection (steer mid-turn)")
    provider = FakeProvider([
        {"message": fake_msg(tool_calls=[
            _tool_call("c1", "fake_tool", {})])},
        {"message": fake_msg(text="after steer.")},
    ])
    engine = make_engine(provider, bridge=FakeBridge())
    steered = []
    for event in engine.chat_stream("go"):
        if event.type == "tool_call" and not steered:
            steered.append(True)
            engine.steer("also check the tests")
    check("interjection drained into history with user_query framing",
          any("<user_query>" in str(m.get("content", ""))
              for m in engine.messages))
    check("two sampling rounds", len(provider.calls) == 2)


def test_engine_abort():
    print("— engine abort")
    provider = FakeProvider([
        {"message": fake_msg(text="part one.")},
    ])
    engine = make_engine(provider, bridge=FakeBridge())
    events = []
    for event in engine.chat_stream("go"):
        events.append(event)
        if event.type == "start":
            engine.abort()
    check("abort interrupts with error",
          any(e.type == "error" and "interrupted" in (e.error or "").lower()
              for e in events))


def test_engine_doom_loop_recovery():
    print("— engine doom-loop recovery")
    # Text-only responses END the turn, so the repetition signal must
    # accumulate across tool-calling rounds (identical tool signature
    # each round — the Rust doom-loop signal shape).
    repeat = lambda: {"message": fake_msg(tool_calls=[
        _tool_call("d1", "fake_tool", {"x": 1})])}
    provider = FakeProvider([
        repeat(),
        repeat(),
        repeat(),
        {"message": fake_msg(text="recovered answer.")},
    ])
    engine = make_engine(provider, bridge=FakeBridge())
    events = list(engine.chat_stream("go"))
    check("doom loop detected → recovery reminder",
          any(e.type == "reminder" and "Doom loop" in (e.content or "")
              for e in events))


def test_engine_completion_requirement():
    print("— engine completion requirement")
    from agents.grok.definition import AgentDefinition, CompletionRequirement
    provider = FakeProvider([
        {"message": fake_msg(text="done-ish.")},
        {"message": fake_msg(tool_calls=[
            _tool_call("c1", "task_complete", {"summary": "finished"})])},
    ])
    definition = AgentDefinition(
        name="strict", completion_requirement=CompletionRequirement(
            requires_task_complete_call=True))
    engine = make_engine(provider, bridge=FakeBridge(tools=("task_complete",)))
    engine.definition = definition
    events = list(engine.chat_stream("go"))
    check("completion requirement forced task_complete",
          len(provider.calls) == 2
          and any(m.get("role") == "tool" and m.get("tool_call_id") == "c1"
                  for m in engine.messages))


# ══════════════════════════════════════════════════════════════════════════════

def main():
    print("=" * 70)
    print("Grok workflow suite (agents/grok ↔ grok-build-main)")
    print("=" * 70)
    test_token_estimation()
    test_circuit_breaker()
    test_input_policy()
    test_interjections()
    test_chat_state()
    test_tool_runtime()
    test_sampling()
    test_session_events()
    test_memory_files()
    test_hunk_tracker()
    test_session_persistence()
    test_compaction_full()
    test_hook_gates()
    test_engine_tool_loop()
    test_engine_interjection_steer()
    test_engine_abort()
    test_engine_doom_loop_recovery()
    test_engine_completion_requirement()
    print("\n" + "=" * 70)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    print("=" * 70)
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
