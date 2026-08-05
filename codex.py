#!/usr/bin/env python
# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
╔══════════════════════════════════════════════════════════════════════════════╗
║                    Codex Local — CLI Entry Point                            ║
║                                                                            ║
║  This is the MAIN ENTRY POINT for Codex Local. Run this file to start      ║
║  the application in one of several modes:                                  ║
║                                                                            ║
║  Usage:                                                                    ║
║    python codex.py                      Interactive chat session (CLI)      ║
║    python codex.py run "your task"      One-shot AI task, then exit         ║
║    python codex.py web                  Launch web UI (browser at :5050)    ║
║    python codex.py web 0.0.0.0 8080    Web UI on custom host & port        ║
║    python codex.py config               Show configuration                  ║
║    python codex.py help                 Show help                           ║
║    python codex.py "any task"           Shorthand for one-shot task         ║
║                                                                            ║
║  Powered by: DeepSeek V4 (deepseek-v4-pro / deepseek-v4-flash)            ║
╚══════════════════════════════════════════════════════════════════════════════╝
"""

import sys
import os

# ══════════════════════════════════════════════════════════════════════════════
# Console encoding — ensure UTF-8 output on Windows (GBK codepages crash on
# emoji banners/help). Reconfigure before any print().
# ══════════════════════════════════════════════════════════════════════════════

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

# ══════════════════════════════════════════════════════════════════════════════
# Path Setup — ensure project root is on sys.path
# ══════════════════════════════════════════════════════════════════════════════

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import Config
from CLI.cli import interactive_mode, run_one_shot, print_banner, help_text


# ══════════════════════════════════════════════════════════════════════════════
# IPP v0.2.2 boot — every run boots the full IPP topology (Constructor + Executors)
# ══════════════════════════════════════════════════════════════════════════════

def _boot_ipp() -> dict:
    """Auto-register all IPP Json Files and bind every node's handler.

    The IPP Constructor is invoked lazily at first execute()/construct();
    registration is the mandatory bootstrap step for the whole platform.
    """
    from ipp.api import auto_register, summary, audit_verify
    count = auto_register()
    s = summary()
    ok, detail = audit_verify()
    return {"registered": count, "total": s["total_nodes"],
            "constructed": s["constructed"], "audit": ok}


def main():
    """
    Parse command-line arguments and route to the appropriate mode.

    Routing logic:
        no args              → interactive_mode()
        run <task>           → run_one_shot(<task>)
        web [host] [port]    → start Flask web server
        config               → print configuration
        help / --help / -h   → print help
        anything else        → treat as one-shot task
    """
    args = sys.argv[1:]

    # IPP v0.2.2: mandatory platform bootstrap before any mode
    ipp_status = _boot_ipp()

    # Case 1: No arguments → interactive CLI mode
    if not args:
        interactive_mode()

    # Case 2: `codex run "task description"` → one-shot
    elif args[0] == "run" and len(args) > 1:
        run_one_shot(" ".join(args[1:]))

    # Case 3: `codex schedule` → interactive mode (for schedule mgmt)
    elif args[0] == "schedule":
        interactive_mode()

    # Case 4: `codex web [host] [port]` → Flask web server
    elif args[0] == "web":
        if not Config.validate():
            return
        from ui import start_web
        host = args[1] if len(args) > 1 else "127.0.0.1"
        port = int(args[2]) if len(args) > 2 else 5050
        start_web(host=host, port=port, debug=False)

    # Case 5: `codex config` → show configuration
    elif args[0] == "config":
        if Config.validate():
            print("\n⚙️  Codex Local Configuration:")
            Config.display()
        print("\n🧬 IPP v0.2.2 platform:")
        print(f"  Nodes registered : {ipp_status['registered']} / {ipp_status['total']}")
        print(f"  Executors built  : {ipp_status['constructed']}")
        print(f"  Audit chain      : {'OK' if ipp_status['audit'] else 'BROKEN'}")

    # Case 6: `codex help` or `codex --help` → show help
    elif args[0] in ("help", "--help", "-h"):
        print_banner()
        help_text()

    # Case 7: Anything else → treat as a one-shot task
    else:
        run_one_shot(" ".join(args))


# ══════════════════════════════════════════════════════════════════════════════
# Script entry point
# ══════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    main()

