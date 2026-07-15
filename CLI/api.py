"""
CLI API — decentralized module interface for the terminal CLI.

This is the SINGLE public entry point for the CLI module.
All other modules should import from here, never from internal files.

Exports:
  • interactive_mode  — REPL chat loop with slash commands
  • run_one_shot      — Single task execution, prints result, exits
  • print_banner      — ASCII art "Codex Local" banner
  • help_text         — Full slash command reference
"""

from CLI.cli import interactive_mode, run_one_shot, print_banner, help_text

__all__ = ["interactive_mode", "run_one_shot", "print_banner", "help_text"]
