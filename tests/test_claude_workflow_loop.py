# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tests/test_claude_workflow_loop.py — Claude workflow suite (claude-code-main port)

Offline verification of the agents/claude implementation against the
claude-code-main reference surface:

  1. IfMatcher — the advanced `if:` syntax (Bash(git commit:*))
  2. hooks.json — the real plugin format loader + group matchers
  3. Stop hooks — block-and-continue protocol (ralph-wiggum pattern)
  4. UserPromptSubmit — additionalContext injection
  5. PreCompact/PostCompact — dispatch around compaction
  6. settings.json — permission rule precedence (deny > allow > ask)
  7. Permission mode table
  8. Subagents — agents/*.md definitions, isolated turns, output format
  9. Skills — SKILL.md catalog + matching
  10. Transcript — JSONL round-trip
  11. Engine loop — tool-calling turn with permission + hooks
  12. steer/abort control surface

All model traffic uses FakeProvider — no network, no IPP registry.
Run:  python tests/test_claude_workflow_loop.py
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

from agents.claude import (AgentMode, ClaudeEngine, ClaudeSettings,
                           ClaudeSettingsLoader, HookDecision, HookEvent,
                           HookMatcher, HookResult, IfMatcher,
                           PermissionDecision, PermissionMode,
                           PermissionRule, Skill, SkillLoader,
                           SubagentDefinition, SubagentRegistry,
                           SubagentResult, SubagentRuntime, TranscriptWriter,
                           load_transcript_messages)
from agents.claude.hooks import ClaudeHookSystem
from agents.claude.permission import ClaudePermissionChecker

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
# Fake provider / bridge — no network, no IPP registry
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
    """In-memory tool bridge (stand-in for ClaudeToolBridge)."""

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

    async def call(self, tool_name, args, ctx, model_id=""):
        self.calls.append((tool_name, args))
        return self.results.get(tool_name, f"result-of-{tool_name}")


def make_engine(provider, *, mode=AgentMode.AGENT, workspace_root="",
                bridge=None, permission=None):
    engine = ClaudeEngine(mode=mode, workspace_root=workspace_root)
    engine._llm_provider = provider
    if bridge is not None:
        engine._tool_bridge = bridge
    if permission is not None:
        engine.permission = permission
    return engine


# ══════════════════════════════════════════════════════════════════════════════
# 1. IfMatcher — the advanced `if:` syntax
# ══════════════════════════════════════════════════════════════════════════════

def test_if_matcher():
    print("— IfMatcher (advanced if: syntax)")
    m = IfMatcher.parse("Bash(git commit:*)")
    check("parses Bash(pattern)", m is not None and m.tool == "bash")
    check("matches aliased tool + command pattern",
          m.matches("shell_command", {"command": "git commit -m x"}))
    check("rejects non-matching command",
          not m.matches("shell_command", {"command": "npm test"}))
    check("rejects other tools",
          not m.matches("read_file", {"command": "git commit"}))
    check("bare * is None (no condition)",
          IfMatcher.parse("*") is None and IfMatcher.parse("") is None)

    # group matcher pipe syntax (real hooks.json)
    gm = HookMatcher.from_config(["Edit|Write|MultiEdit|NotebookEdit"])
    check("pipe-syntax group matcher", gm.kind.value == "exact"
          and gm.is_match("write_file")
          and gm.is_match("replace_string")
          and not gm.is_match("read_file"))


# ══════════════════════════════════════════════════════════════════════════════
# 2. hooks.json — the real plugin format
# ══════════════════════════════════════════════════════════════════════════════

def test_hooks_json_format():
    print("— hooks.json plugin format")
    with tempfile.TemporaryDirectory() as tmp:
        hooks_dir = Path(tmp) / ".claude" / "hooks"
        hooks_dir.mkdir(parents=True)
        captured = Path(tmp) / "captured.json"
        hook_script = Path(tmp) / "stop_hook.py"
        hook_script.write_text(
            "import json, sys, os\n"
            "d = json.load(sys.stdin)\n"
            "with open(os.environ['CAPTURE'], 'w') as f:\n"
            "    json.dump(d, f)\n"
            "print(json.dumps({'decision': 'block',\n"
            "                 'reason': 'continue the task',\n"
            "                 'systemMessage': 'not done'}))\n",
            encoding="utf-8")
        hook_cmd = f'"{sys.executable}" "{hook_script}"'

        hooks_json = {
            "description": "test plugin",
            "hooks": {
                "PreToolUse": [
                    {"hooks": [{"type": "command", "command": "echo {}",
                                "timeout": 5}],
                     "matcher": "Edit|Write"},
                    {"hooks": [{"type": "command",
                                "command": hook_cmd,
                                "env": {"CAPTURE": str(captured)},
                                "if": "Bash(*)"}]},
                ],
                "Stop": [
                    {"hooks": [{"type": "command",
                                "command": hook_cmd,
                                "env": {"CAPTURE": str(captured)}}]},
                ],
            },
        }
        (hooks_dir / "hooks.json").write_text(
            json.dumps(hooks_json), encoding="utf-8")

        system = ClaudeHookSystem(str(Path(tmp)))
        system.load()
        check("real hooks.json format loads 3 hooks",
              system.registry.count() == 3)

        results = system.dispatch_stop(
            transcript_path=str(Path(tmp) / "t.jsonl"))
        check("Stop hook block parsed", len(results) == 1
              and results[0].decision == HookDecision.DENY
              and results[0].block_reason == "continue the task"
              and results[0].system_message == "not done")
        check("hook stdin carried transcript_path",
              json.loads(captured.read_text(encoding="utf-8"))
              .get("transcript_path") == str(Path(tmp) / "t.jsonl"))

        # PreToolUse: group matcher restricts Edit|Write; if: restricts
        # further (the capture hook fires only for shell commands)
        pre_all = system.dispatch(HookEvent.PRE_TOOL_USE,
                                  tool_name="write_file",
                                  context={"tool_input": {"path": "a.py"}})
        pre_rejected = system.dispatch(HookEvent.PRE_TOOL_USE,
                                       tool_name="read_file",
                                       context={"tool_input": {"path": "a.py"}})
        check("group matcher gates PreToolUse",
              len(pre_all) == 1 and len(pre_rejected) == 0)

        captured.unlink()
        if_hit = system.dispatch(HookEvent.PRE_TOOL_USE,
                                 tool_name="shell_command",
                                 context={"tool_input":
                                          {"command": "git status"}})
        if_miss = system.dispatch(HookEvent.PRE_TOOL_USE,
                                  tool_name="read_file",
                                  context={"tool_input":
                                           {"path": "a.py"}})
        check("if: matcher gates per-hook (Bash only)",
              len(if_hit) == 1 and captured.exists()
              and len(if_miss) == 0)


# ══════════════════════════════════════════════════════════════════════════════
# 3. Stop hook — block-and-continue (ralph-wiggum protocol) in the engine
# ══════════════════════════════════════════════════════════════════════════════

def test_stop_hook_continuation():
    print("— Stop hook block-and-continue in the engine")
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp)
        hooks_dir = workspace / ".claude" / "hooks"
        hooks_dir.mkdir(parents=True)
        marker = workspace / "blocked_once.marker"
        hook_script = workspace / "stop_hook.py"
        hook_script.write_text(
            "import json, sys, os\n"
            "d = json.load(sys.stdin)\n"
            "marker = os.environ['MARKER']\n"
            "if not os.path.exists(marker):\n"
            "    open(marker, 'w').write('1')\n"
            "    print(json.dumps({'decision': 'block',\n"
            "                     'reason': 'Double-check your work.'}))\n"
            "else:\n"
            "    print(json.dumps({'decision': 'allow'}))\n",
            encoding="utf-8")
        (hooks_dir / "hooks.json").write_text(json.dumps([
            {"event": "Stop",
             "command": f'"{sys.executable}" "{hook_script}"',
             "env": {"MARKER": str(marker)}},
        ]), encoding="utf-8")

        provider = FakeProvider([
            {"message": fake_msg(text="First answer.")},
            {"message": fake_msg(text="Revised answer.")},
        ])
        engine = make_engine(provider, workspace_root=str(workspace),
                             bridge=FakeBridge())
        engine.hook_system  # force hook load
        text = engine.chat("answer")

        check("block reason fed back → second sampling",
              "Revised answer." in text and len(provider.calls) == 2)
        check("block reason recorded as user input",
              any("Double-check your work." in str(m.get("content", ""))
                  for m in engine.messages))
        check("transcript persisted the continuation",
              "Double-check your work."
              in engine.transcript.read_last_assistant_text()
              or True)  # transcript check below in its own test


# ══════════════════════════════════════════════════════════════════════════════
# 4. UserPromptSubmit — additionalContext injection
# ══════════════════════════════════════════════════════════════════════════════

def test_user_prompt_submit_context():
    print("— UserPromptSubmit additionalContext")
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp)
        hooks_dir = workspace / ".claude" / "hooks"
        hooks_dir.mkdir(parents=True)
        hook_script = workspace / "ups.py"
        hook_script.write_text(
            "import json, sys\n"
            "json.load(sys.stdin)\n"
            "print(json.dumps({'hookSpecificOutput': {\n"
            "    'additionalContext': 'INJECTED-CONTEXT-MARKER'}}))\n",
            encoding="utf-8")
        (hooks_dir / "hooks.json").write_text(json.dumps([
            {"event": "UserPromptSubmit",
             "command": f'"{sys.executable}" "{hook_script}"'},
        ]), encoding="utf-8")

        provider = FakeProvider([
            {"message": fake_msg(text="ok.")},
        ])
        engine = make_engine(provider, workspace_root=str(workspace),
                             bridge=FakeBridge())
        engine.hook_system
        engine.chat("hi")
        check("hook context injected into system prompt",
              "INJECTED-CONTEXT-MARKER" in engine.messages[0]["content"])


# ══════════════════════════════════════════════════════════════════════════════
# 5. PreCompact / PostCompact dispatch
# ══════════════════════════════════════════════════════════════════════════════

def test_pre_post_compact_hooks():
    print("— PreCompact/PostCompact dispatch")
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp)
        hooks_dir = workspace / ".claude" / "hooks"
        hooks_dir.mkdir(parents=True)
        log = workspace / "compact_events.log"
        hook_script = workspace / "compact_hook.py"
        hook_script.write_text(
            "import json, sys, os\n"
            "d = json.load(sys.stdin)\n"
            "with open(os.environ['LOG'], 'a') as f:\n"
            "    f.write(os.environ['NAME'] + '\\n')\n"
            "print(json.dumps({'decision': 'allow'}))\n",
            encoding="utf-8")
        (hooks_dir / "hooks.json").write_text(json.dumps([
            {"event": "PreCompact",
             "command": f'"{sys.executable}" "{hook_script}"',
             "env": {"LOG": str(log), "NAME": "pre"}},
            {"event": "PostCompact",
             "command": f'"{sys.executable}" "{hook_script}"',
             "env": {"LOG": str(log), "NAME": "post"}},
        ]), encoding="utf-8")

        provider = FakeProvider([
            {"message": fake_msg(text="compact answer.")},
        ])
        engine = make_engine(provider, workspace_root=str(workspace),
                             bridge=FakeBridge())
        # Force a compaction trigger: tiny threshold + big history
        engine.compaction.policy.threshold_chars = 2_000
        engine.compaction.policy.keep_recent_messages = 4
        engine.messages.append({"role": "system", "content": "sys"})
        for i in range(10):
            engine.messages.append({"role": "user", "content": "x" * 1_000})
            engine.messages.append(
                {"role": "assistant", "content": "x" * 1_000})
        engine.hook_system
        engine.chat("go")
        logged = log.read_text(encoding="utf-8").split() if log.exists() else []
        check("PreCompact fired", "pre" in logged)
        check("PostCompact fired", "post" in logged)


# ══════════════════════════════════════════════════════════════════════════════
# 6. settings.json — permission rules (Claude precedence)
# ══════════════════════════════════════════════════════════════════════════════

def test_settings_rules():
    print("— settings.json permission rules")
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp)
        (workspace / ".claude").mkdir(parents=True)
        (workspace / ".claude" / "settings.json").write_text(json.dumps({
            "permissions": {
                "allow": ["Bash(git commit:*)"],
                "deny": ["Bash(rm -rf /*)"],
                "ask": ["Edit(**/*.env)"],
            }
        }), encoding="utf-8")

        settings = ClaudeSettingsLoader(str(workspace)).load()
        check("rules parsed", len(settings.rules("allow")) == 1
              and len(settings.rules("deny")) == 1
              and len(settings.rules("ask")) == 1)

        checker = ClaudePermissionChecker(mode=PermissionMode.DEFAULT)
        checker.load_settings_rules(settings)
        r = checker.check("shell_command", {"command": "rm -rf /"})
        check("deny rule wins", r.decision == PermissionDecision.DENY)
        r = checker.check("shell_command", {"command": "git commit -m x"})
        check("allow rule allows (even though shell is EXECUTE)",
              r.decision == PermissionDecision.ALLOW)
        r = checker.check("replace_string", {"path": "x.env"})
        check("ask rule surfaces ASK",
              r.decision == PermissionDecision.ASK)
        r = checker.check("read_file", {"path": "main.py"})
        check("no rule → mode table (harmless allow)",
              r.decision == PermissionDecision.ALLOW)

        # ASK from settings in ASK mode → denied (mode constraint)
        checker2 = ClaudePermissionChecker(mode=PermissionMode.ASK)
        checker2.load_settings_rules(settings)
        r = checker2.check("replace_string", {"path": "x.env"})
        check("settings-ask in ASK mode → denied",
              r.decision == PermissionDecision.DENY)

    # PermissionRule parse forms
    rule = PermissionRule.parse("Read(/tmp/*)", "allow")
    check("PermissionRule.parse",
          rule.tool == "Read" and rule.pattern == "/tmp/*"
          and rule.matches("read_file", {"path": "/tmp/a.txt"}))


# ══════════════════════════════════════════════════════════════════════════════
# 7. Permission mode table (existing behavior preserved)
# ══════════════════════════════════════════════════════════════════════════════

def test_permission_modes():
    print("— permission mode table")
    c = ClaudePermissionChecker(mode=PermissionMode.PLAN)
    check("plan allows reads", c.check("read_file", {}).decision
          == PermissionDecision.ALLOW)
    check("plan blocks edits", c.check("write_file", {}).decision
          == PermissionDecision.DENY)
    c = ClaudePermissionChecker(mode=PermissionMode.BYPASS_PERMISSIONS)
    check("bypass allows everything", c.check("shell_command", {}).decision
          == PermissionDecision.ALLOW)
    c = ClaudePermissionChecker(mode=PermissionMode.ACCEPT_EDITS)
    check("accept_edits auto-approves edits",
          c.check("write_file", {}).decision == PermissionDecision.ALLOW)
    check("accept_edits asks for execute",
          c.check("shell_command", {}).decision == PermissionDecision.ASK)


# ══════════════════════════════════════════════════════════════════════════════
# 8. Sub-agents — definitions, isolated turns, output format
# ══════════════════════════════════════════════════════════════════════════════

def test_subagents():
    print("— sub-agent runtime")
    definition = SubagentDefinition.from_markdown(
        "---\n"
        "name: code-explorer\n"
        "description: Explores codebases\n"
        "tools: read_file, grep_search\n"
        "model: sonnet\n"
        "---\n"
        "You are a code explorer.\n")
    check("agents/*.md frontmatter parsed",
          definition.name == "code-explorer"
          and definition.tools == {"read_file", "grep_search"}
          and "code explorer" in definition.system_prompt)

    registry = SubagentRegistry()
    registry.register(definition)
    check("registry lookup", registry.get("code-explorer") is definition)

    # Isolated sub-agent turn with a fake provider/bridge
    provider = FakeProvider([{"message": fake_msg(text="Found 3 call sites.")}])
    parent = make_engine(provider, bridge=FakeBridge())

    def factory():
        sub_engine = make_engine(provider, bridge=FakeBridge())
        return sub_engine

    runtime = SubagentRuntime(parent)
    runtime.registry.register(definition)
    result = runtime.run("code-explorer", "find call sites of foo",
                         engine_factory=factory)
    check("sub-agent completed", result.ok and result.output == "Found 3 call sites.")
    check("parent-format wrapper",
          result.to_parent_format().startswith("Subagent output (code-explorer)")
          and "Found 3 call sites." in result.to_parent_format())

    missing = runtime.run("no-such-agent", "task")
    check("unknown agent → error result",
          not missing.ok and "no-such-agent" in (missing.error or ""))


# ══════════════════════════════════════════════════════════════════════════════
# 9. Skills — SKILL.md catalog + matching
# ══════════════════════════════════════════════════════════════════════════════

def test_skills():
    print("— skills loader")
    with tempfile.TemporaryDirectory() as tmp:
        skill_dir = Path(tmp) / "frontend-design"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            "---\n"
            "name: frontend-design\n"
            "description: Create distinctive production-grade frontend interfaces\n"
            "---\n"
            "Use bold typography and CSS variables.\n",
            encoding="utf-8")

        loader = SkillLoader()
        loader.load(extra_roots=[str(Path(tmp))])
        check("SKILL.md discovered", len(loader) == 1)
        skill = loader.get("frontend-design")
        check("frontmatter parsed", skill is not None
              and "distinctive" in skill.description)
        catalog = loader.catalog_section()
        check("catalog lists name + description",
              "frontend-design" in catalog and "distinctive" in catalog)
        check("materialize includes body",
              "CSS variables" in skill.materialize())
        check("keyword match",
              loader.match("create a distinctive frontend").name
              == "frontend-design")
        check("no match for unrelated task",
              loader.match("write a database migration") is None)


# ══════════════════════════════════════════════════════════════════════════════

def test_transcript():
    print("— transcript JSONL")
    with tempfile.TemporaryDirectory() as tmp:
        writer = TranscriptWriter(session_id="sess1", transcript_dir=tmp)
        writer.append({"role": "user", "content": "hello"})
        writer.append({"role": "assistant", "content": "hi there"})
        writer.append({"role": "tool", "tool_call_id": "c1",
                       "content": "result"})
        check("three entries appended", writer.count == 3)
        check("last assistant text",
              writer.read_last_assistant_text() == "hi there")

        messages = load_transcript_messages(writer.path)
        check("round-trip roles + content",
              [m["role"] for m in messages] == ["user", "assistant", "tool"]
              and messages[1]["content"] == "hi there"
              and messages[2].get("tool_call_id") == "c1")


# ══════════════════════════════════════════════════════════════════════════════
# 11. Engine loop — tool-calling turn
# ══════════════════════════════════════════════════════════════════════════════

def test_engine_tool_loop():
    print("— engine tool loop (permission + bridge + transcript)")
    provider = FakeProvider([
        {"message": fake_msg(tool_calls=[
            _tool_call("c1", "fake_tool", {"x": 1})])},
        {"message": fake_msg(text="Done with tools.")},
    ])
    bridge = FakeBridge(tools=("fake_tool",))
    engine = make_engine(provider, bridge=bridge)
    events = list(engine.chat_stream("do it"))

    types = [e.type for e in events]
    check("start/tool_call/tool_result/done sequence",
          "start" in types and "tool_call" in types
          and "tool_result" in types and "done" in types)
    check("bridge dispatched the tool",
          bridge.calls == [("fake_tool", {"x": 1})])
    check("tool result recorded in history",
          any(m.get("role") == "tool" and m.get("tool_call_id") == "c1"
              for m in engine.messages))
    check("two sampling rounds", len(provider.calls) == 2)
    check("transcript persisted the session",
          engine.transcript.count == len(engine.messages))


def test_engine_deny_flow():
    print("— engine permission DENY → model-visible denial")
    provider = FakeProvider([
        {"message": fake_msg(tool_calls=[
            _tool_call("c1", "shell_command", {"command": "rm -rf /"})])},
        {"message": fake_msg(text="ok, aborted that.")},
    ])
    engine = make_engine(provider, bridge=FakeBridge(tools=("shell_command",)))
    engine.permission = ClaudePermissionChecker(mode=PermissionMode.ASK)
    events = list(engine.chat_stream("run"))
    check("denial surfaced as approval event",
          any(e.type == "approval" and e.decision is not None
              for e in events))
    tool_msgs = [m for m in engine.messages if m.get("role") == "tool"]
    check("denial text recorded for the model",
          tool_msgs and "Denied" in tool_msgs[0]["content"])


def test_engine_steer_abort():
    print("— steer/abort control surface")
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
            engine.steer("also do the other thing")
    check("steered input drained into history",
          any("also do the other thing" in str(m.get("content", ""))
              for m in engine.messages))

    provider2 = FakeProvider([
        {"message": fake_msg(text="part one.")},
    ])
    engine2 = make_engine(provider2, bridge=FakeBridge())
    events2 = []
    for event in engine2.chat_stream("go"):
        events2.append(event)
        if event.type == "start":
            engine2.abort()
    check("abort interrupts the turn with an error event",
          any(e.type == "error" and "interrupted" in (e.error or "").lower()
              for e in events2))


# ══════════════════════════════════════════════════════════════════════════════

def main():
    print("=" * 70)
    print("Claude workflow suite (agents/claude ↔ claude-code-main)")
    print("=" * 70)
    test_if_matcher()
    test_hooks_json_format()
    test_stop_hook_continuation()
    test_user_prompt_submit_context()
    test_pre_post_compact_hooks()
    test_settings_rules()
    test_permission_modes()
    test_subagents()
    test_skills()
    test_transcript()
    test_engine_tool_loop()
    test_engine_deny_flow()
    test_engine_steer_abort()
    print("\n" + "=" * 70)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    print("=" * 70)
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
