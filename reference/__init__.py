"""
reference package — Reference Protocol (RP) implementation.

A decentralized reference and research database for downloading,
storing, searching, and managing academic papers (primarily from
ArXiv) and other reference materials. Each IPP in the system can
search papers, fetch metadata, and maintain a structured dataset.

Exports:
  • ReferenceManager  — ArXiv paper fetcher, dataset manager, search
  • get_reference_manager — Singleton accessor
"""

from reference.api import ReferenceManager, get_reference_manager, Paper

__all__ = ["ReferenceManager", "get_reference_manager", "Paper"]
