# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""Insert the uniform IPP v0.2.8 pattern header into folder modules.

Every folder node module (ipp_object.py / ipp_executor.py) gains a
comment block right after the license header explaining the IPP role of
the file: which runtime peer it realizes, which of the ten layers
(Λ1–Λ10) it owns, and how it plugs into the F → Γ → (Ω, Ξ) pipeline.
Comments only — zero logic changes.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_PARTS = ("vscode-main", "codex-main", "claude-code-main",
              "grok-build-main", "node_modules", "__pycache__", ".git")

LICENSE_TAIL = (
    "# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.\n"
)

OBJECT_HEADER = """
# ═══════════════════════════════════════════════════════════════════════════
# IPP v0.2.8 — THIS FILE REALIZES Ω (the Object) OF ONE NODE
# ═══════════════════════════════════════════════════════════════════════════
# Pipeline:  F (this folder's ipp.json) × 𝒢 ──► Γ (ipp/constructor.py)
#            ──► (Ω_k, Ξ_k) per channel — this module owns the Ω side.
#
# The Object owns the COMPUTATION layers of the ten-layer taxonomy
# (spec §7.1, Theorem 3): Λ1 Payload, Λ2 Metadata, Λ3 Control/Status,
# Λ4 Routing/Addressing, Λ6 Schema/Template — carried by the Ports
# declared in ipp.json. The ENFORCEMENT layers (Λ5 Integrity, Λ7
# Policy, Λ8 Provenance, Λ9 Error, Λ10 Topology) live in the sibling
# ipp_executor.py / ipp/executor.py.
#
# Pattern used here (the folder convention):
#   • a module-level singleton + lock → get_ipp_object() — the folder
#     owns construction; Γ is invoked once per process
#   • the class subclasses ipp.object.IPPObject and binds the folder's
#     handler H (from the sibling ipp_executor module) — H is the
#     node's core transformation: Payload × Context → Payload
#   • channel_id="default" — single-channel folders; multi-channel
#     nodes construct one object per channel (|I| = 2n + 1 peers)
#   • the registry discovers this file via register_folder()
# ═══════════════════════════════════════════════════════════════════════════
"""

EXECUTOR_HEADER = """
# ═══════════════════════════════════════════════════════════════════════════
# IPP v0.2.8 — THIS FILE REALIZES Ξ (the Executor) + H OF ONE NODE
# ═══════════════════════════════════════════════════════════════════════════
# Pipeline:  F (this folder's ipp.json) × 𝒢 ──► Γ (ipp/constructor.py)
#            ──► (Ω_k, Ξ_k) per channel — this module owns the Ξ side
#            AND the handler H that the Object binds.
#
# This is the folder's PUBLIC IPP SURFACE — the uniform 5-function
# contract every folder exposes (the platform's decentralized entry
# points, spec §7.3):
#     ipp_definition()  → F (the folder's IPP Json File)
#     get_ipp_executor()/ipp_executor() → the constructed Ξ (guardrail
#         envelope: ι_pre → π → [Ω.run] → ι_post → ρ → τ*_dispatch)
#     execute_ipp(payload) → guarded execution through that envelope
#     register_ipp()    → register this node in the decentralized
#         registry (graph context 𝒢, §3.2)
#
# The Executor owns the ENFORCEMENT layers of the ten-layer taxonomy
# (spec §7.1, Theorem 3): Λ5 Integrity (ξ_decl.integrity), Λ7 Policy,
# Λ8 Provenance, Λ9 Error, Λ10 Edge/Topology (external K_τ + internal
# topology). The COMPUTATION layers (Λ1–Λ4, Λ6) live in the sibling
# ipp_object.py.
#
# The handler H defined here (`_handler`) is the node's core
# transformation — a pure routing function (routers), a real engine
# driver (agents.*), a provider driver (llms.*), etc. It runs INSIDE
# the envelope only (Invariant I2 — no bypass).
# ═══════════════════════════════════════════════════════════════════════════
"""


def main() -> int:
    obj_files, ex_files = [], []
    for p in sorted(ROOT.rglob("*.py")):
        if p.is_file() and not any(part in SKIP_PARTS for part in p.parts):
            name = p.name
            if name == "ipp_object.py":
                obj_files.append(p)
            elif name == "ipp_executor.py":
                ex_files.append(p)
    # skip the CORE files (they live under ipp/ which is excluded by
    # SKIP_PARTS? no — 'ipp' is a part, but we only matched names above;
    # the core files are ipp/object.py and ipp/executor.py, not
    # ipp_object.py) — nothing to skip here.
    for path in obj_files:
        _insert(path, OBJECT_HEADER)
    for path in ex_files:
        _insert(path, EXECUTOR_HEADER)
    print(f"annotated {len(obj_files)} ipp_object.py + {len(ex_files)} "
          f"ipp_executor.py")
    return 0


def _insert(path: Path, header: str) -> None:
    text = path.read_text(encoding="utf-8")
    marker = "IPP v0.2.8 — THIS FILE REALIZES"
    if marker in text:
        return  # already annotated
    idx = text.find(LICENSE_TAIL)
    if idx < 0:
        print(f"  [SKIP] {path}: license header not found")
        return
    insert_at = idx + len(LICENSE_TAIL)
    path.write_text(text[:insert_at] + header + text[insert_at:],
                    encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
