#!/usr/bin/env python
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
# Path Setup — ensure project root is on sys.path
# ══════════════════════════════════════════════════════════════════════════════

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import Config
from CLI.api import interactive_mode, run_one_shot, print_banner, help_text


# ══════════════════════════════════════════════════════════════════════════════
# Main Entry Point — Command Routing
# ══════════════════════════════════════════════════════════════════════════════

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
        from ui.api import start_web
        host = args[1] if len(args) > 1 else "127.0.0.1"
        port = int(args[2]) if len(args) > 2 else 5050
        start_web(host=host, port=port, debug=False)

    # Case 5: `codex config` → show configuration
    elif args[0] == "config":
        if Config.validate():
            print("\n⚙️  Codex Local Configuration:")
            Config.display()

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

