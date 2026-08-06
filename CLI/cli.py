# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
Codex Local — CLI Interface

Provides:
  • Interactive chat mode (REPL with slash commands)
  • One-shot task execution
  • ASCII art banner and help text
  • Supports both Codex (legacy) and Copilot (enhanced) engines

Usage:
    python codex.py                    # Interactive mode (Copilot engine)
    python codex.py --engine codex     # Use legacy Codex engine
    python codex.py --engine copilot   # Use enhanced Copilot engine (default)
    python codex.py run "task"         # One-shot with Copilot engine
"""

import sys
from config import Config
from agents import CodexEngine, create_engine  # Copilot enhanced
from chat_history import TaskScheduler

# ── Engine selection ──────────────────────────────────────────────────

def _get_engine(engine_type: str = "copilot", mode: str = "agent", autopilot: bool = False) -> CodexEngine:
    """Create an engine instance based on type.

    - 'copilot': Enhanced engine with tool registry, validation, hooks, autopilot
    - 'codex': Original Codex engine (backward-compatible)
    """
    if engine_type == "codex":
        from agents.codex import CodexEngine as LegacyEngine
        return LegacyEngine()
    return create_engine(mode=mode, autopilot=autopilot)

# ══════════════════════════════════════════════════════════════════════════════
# Banner & Help
# ══════════════════════════════════════════════════════════════════════════════

def print_banner():
    """Print the ASCII art Codex Local banner."""
    print(r"""
   ____          _             _                _
  / ___|___   __| | _____  __ | |    ___   ___ | |
 | |   / _ \ / _` |/ _ \ \/ / | |   / _ \ / _ \| |
 | |__| (_) | (_| |  __/>  <  | |__| (_) | (_) | |
  \____\___/ \__,_|\___/_/\_\ |_____\___/ \___/|_|
    """)
    print("  Codex Local — AI Coding Agent (DeepSeek V4)")
    print("  Type /help for commands, /quit to exit\n")


def help_text():
    """Print the full list of available slash commands."""
    print("""
📖 Codex Local Commands:
─────────────────────────────────────────────────────────
  /help          Show this help
  /config        Show current configuration (API key masked)
  /reset         Clear conversation history
  /files         List workspace files
  /read <path>   Read a file directly (bypasses AI)
  /run <cmd>     Run a shell command directly
  /schedule list    List all scheduled tasks
  /schedule add <name> <minutes> <description>
  /schedule remove <name>
  /schedule start   Start background scheduler
  /ipp nodes        List all IPP v0.2.8 nodes (guardrail-enforced)
  /ipp execute <node_id> <json>   Execute a node via its Executor
  /ipp verify       Verify the audit hash chain (invariant I5)
  /quit          Exit
─────────────────────────────────────────────────────────
  💡 Tip: Just type any task in natural language!
     Example: "create a file called hello.py with a greeting function"
""")


# ══════════════════════════════════════════════════════════════════════════════
# IPP v0.2.8 CLI surface — the terminal as an IPP client
# ══════════════════════════════════════════════════════════════════════════════

def ipp_command(args: str, rest: str) -> None:
    """Handle the /ipp slash command (nodes | execute | verify | summary).

    All executions go through the IPP Executor guardrail envelope:
    integrity check → policy check → core process → checksum → audit.
    """
    from ipp.api import (auto_register, execute, list_nodes, summary,
                         audit_verify, get_node_info)
    auto_register()
    sub = args.lower() if args else "nodes"

    if sub == "nodes":
        s = summary()
        print(f"\n🧬 IPP v0.2.8 nodes: {s['total_nodes']} registered, "
              f"{s['total_channels']} channels, "
              f"{s['constructed']} constructed")
        for node_id in list_nodes():
            info = get_node_info(node_id)
            built = "✅" if info.get("object") else "▫️"
            chans = ",".join(info.get("channels") or ["default"])
            print(f"  {built} {node_id}  ({info['folder']} · "
                  f"channels: {chans})")

    elif sub == "execute":
        parts = rest.split(maxsplit=1)
        if len(parts) < 1:
            print("Usage: /ipp execute <node_id> <json>")
            print("  e.g. /ipp execute knowledge_graph.kgp "
                  "{\"operation\":\"stats\"}")
            return
        node_id = parts[0]
        import json as _json
        try:
            payload = _json.loads(parts[1]) if len(parts) > 1 else {}
        except _json.JSONDecodeError as e:
            print(f"❌ Invalid JSON payload: {e}")
            return
        try:
            result = execute(node_id, payload)
        except Exception as e:
            print(f"❌ Execution failed: {e}")
            return
        print(f"\n🧬 {node_id} → status={result.record.status}")
        print(f"   input_hash : {result.record.input_hash[:16]}...")
        print(f"   output_sha : {result.record.output_checksum[:16]}...")
        print(f"   duration   : {result.record.duration_ms:.2f} ms")
        print(f"   record     : {result.record.record_hash[:16]}...")
        if result.policy.error_code:
            print(f"   rejected   : {result.policy.error_code}")
        print(f"   output     : {str(result.output)[:300]}")

    elif sub == "verify":
        ok, detail = audit_verify()
        if ok:
            print(f"\n✅ Audit chain OK — {detail}")
        else:
            print(f"\n❌ Audit chain BROKEN — {detail}")

    elif sub == "summary":
        s = summary()
        print(f"\n🧬 IPP v0.2.8 summary: {s['total_nodes']} nodes, "
              f"{s['constructed']} constructed")

    else:
        print("Usage: /ipp [nodes|execute <node_id> <json>|verify|summary]")


# ══════════════════════════════════════════════════════════════════════════════
# Interactive Mode (CLI Chat Loop)
# ══════════════════════════════════════════════════════════════════════════════

def interactive_mode(engine_type: str = "copilot", mode: str = "agent"):
    """
    Run the CLI interactive chat session.

    This is the default mode when you run `python codex.py` with no arguments.
    """
    if not Config.validate():
        return

    print_banner()
    print(f"  Engine: {engine_type.upper()} | Mode: {mode}")
    print(f"  Model: {Config.get_model()}\n")

    agent = _get_engine(engine_type, mode=mode)

    scheduler = TaskScheduler()
    scheduler.set_agent_factory(lambda: _get_engine(engine_type, mode=mode))

    while True:
        try:
            user_input = input("\n🧑 You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n👋 Goodbye!")
            break

        if not user_input:
            continue

        # ── Slash commands ──────────────────────────────────────────────
        if user_input.startswith("/"):
            parts = user_input.split(maxsplit=2)
            cmd = parts[0].lower()
            args = parts[1] if len(parts) > 1 else ""
            rest = parts[2] if len(parts) > 2 else ""

            if cmd == "/quit" or cmd == "/exit":
                print("👋 Goodbye!")
                break

            elif cmd == "/help":
                help_text()

            elif cmd == "/config":
                print("\n⚙️  Configuration:")
                Config.display()

            elif cmd == "/reset":
                agent.reset()
                print("🔄 Conversation reset. Starting fresh!")

            elif cmd == "/mode":
                mode_map = {"ask": "ask", "edit": "edit", "agent": "agent", "plan": "plan"}
                if args in mode_map:
                    agent.mode = type(agent.mode)(mode_map[args])
                    print(f"🔄 Mode switched to: {args}")
                else:
                    print("Usage: /mode <ask|edit|agent|plan>")

            elif cmd == "/tools":
                from tools.copilot.tool_registry import get_tool_registry
                reg = get_tool_registry()
                summary = reg.get_summary()
                print(f"\n🔧 {summary['total_tools']} tools registered:")
                for t in summary["tools"]:
                    dflag = "⏳" if t["deferred"] else "⚡"
                    print(f"  {dflag} {t['name']} ({t['type']})")

            elif cmd == "/files":
                from tools import tool_list_directory
                print(tool_list_directory())

            elif cmd == "/read":
                if not args:
                    print("Usage: /read <file_path>")
                else:
                    from tools import tool_read_file
                    print(tool_read_file(args))

            elif cmd == "/run":
                if not args:
                    print("Usage: /run <shell_command>")
                else:
                    from tools import tool_shell_command
                    print(tool_shell_command(args))

            elif cmd == "/ipp":
                ipp_command(args, rest)

            elif cmd == "/schedule":
                sub = args.lower() if args else ""

                if sub == "list":
                    scheduler.list_tasks()

                elif sub == "add":
                    parts2 = rest.split(maxsplit=3)
                    if len(parts2) < 3:
                        print("Usage: /schedule add <type> <name> <value> <description>")
                        print("  Types: interval | hourly | daily | weekly | once")
                    else:
                        sched_type, sched_name, sched_val = parts2[0], parts2[1], parts2[2]
                        sched_desc = parts2[3] if len(parts2) > 3 else ""
                        try:
                            if sched_type == "interval":
                                scheduler.add_task(sched_name, sched_desc,
                                    schedule_type="interval", interval_minutes=int(sched_val))
                            elif sched_type == "hourly":
                                scheduler.add_task(sched_name, sched_desc,
                                    schedule_type="hourly", interval_hours=int(sched_val))
                            elif sched_type == "daily":
                                scheduler.add_task(sched_name, sched_desc,
                                    schedule_type="daily", time_str=sched_val)
                            elif sched_type == "weekly":
                                day_list = [d.strip().lower()[:3] for d in sched_val.split(",")]
                                scheduler.add_task(sched_name, sched_desc,
                                    schedule_type="weekly", days=day_list)
                            elif sched_type == "once":
                                scheduler.add_task(sched_name, sched_desc or sched_val,
                                    schedule_type="once", datetime_str=sched_val, run_immediately=False)
                            else:
                                print(f"Unknown type: {sched_type}. Use: interval,hourly,daily,weekly,once")
                        except ValueError as e:
                            print(f"❌ Error: {e}")

                elif sub == "remove":
                    scheduler.remove_task(rest)

                elif sub == "start":
                    scheduler.start()

                else:
                    print("Usage: /schedule [list|add|remove|start]")

            else:
                print(f"Unknown command: {cmd}. Type /help for commands.")

        # ── Natural language → AI agent ──────────────────────────────────
        else:
            print(f"\n🤖 Codex: ", end="", flush=True)
            reply = agent.chat(user_input)
            print(f"\n{reply}")


# ══════════════════════════════════════════════════════════════════════════════
# One-Shot Task Mode
# ══════════════════════════════════════════════════════════════════════════════

def run_one_shot(task: str, engine_type: str = "copilot", mode: str = "agent"):
    """
    Execute a single AI task and exit.

    Args:
        task: Natural-language task description.
        engine_type: 'copilot' (enhanced) or 'codex' (legacy)
        mode: 'ask', 'edit', 'agent', or 'plan'
    """
    if not Config.validate():
        return

    agent = _get_engine(engine_type, mode=mode)
    print(f"🚀 Running task: {task}\n")
    result = agent.run_task(task)
    print(f"\n{'='*60}")
    print(result)
    print(f"{'='*60}")
