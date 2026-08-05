# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
reference package — Reference Protocol (RP) implementation.

A decentralized reference and research database for downloading,
storing, searching, and managing academic papers (primarily from
ArXiv) and other reference materials.

api.py has been merged into ipp_executor.py; the implementation lives
in reference/manager.py.

Exports (via the IPP executor surface):
  • ReferenceManager  — ArXiv paper fetcher, dataset manager, search
  • get_reference_manager — Singleton accessor
"""

from reference.ipp_executor import (
    ReferenceManager, get_reference_manager, Paper,
    # IPP v0.2.2 surface
    ipp_definition, ipp_executor, execute_ipp, register_ipp,
)

__all__ = ["ReferenceManager", "get_reference_manager", "Paper",
           "ipp_definition", "ipp_executor", "execute_ipp", "register_ipp"]
