"""
ui API — decentralized module interface for the web UI.

This is the SINGLE public entry point for the UI module.
All other modules should import from here, never from internal files.

Exports:
  • start_web — Launch the Flask web server (http://host:port)
"""

from ui.web_server import start_web

__all__ = ["start_web"]
