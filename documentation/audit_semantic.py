# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""Semantic field audit — process.implementation, template.schema,
payload_validation_schema across every ipp.json."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_PARTS = ("vscode-main", "codex-main", "claude-code-main",
              "grok-build-main", "node_modules", "__pycache__", ".git")


def main() -> int:
    issues = 0
    for f in sorted(ROOT.rglob("ipp.json")):
        if any(x in f.parts for x in SKIP_PARTS):
            continue
        data = json.loads(f.read_text(encoding="utf-8"))
        nid = data["node_id"]
        for c in data.get("channels", []):
            tag = f"{nid}/{c.get('channel_id', '?')}"
            o = c.get("ipp_object") or {}
            proc = o.get("process") or {}
            impl = proc.get("implementation", "")
            if not impl:
                print(f"[MISS] {tag}: process.implementation empty")
                issues += 1
            for pname in ("input", "output"):
                tmpl = ((o.get(pname) or {}).get("template") or {})
                sch = tmpl.get("schema")
                if not isinstance(sch, dict) or not sch:
                    print(f"[MISS] {tag}: {pname}.template.schema empty")
                    issues += 1
            pvs = ((c.get("ipp_executor") or {}).get("integrity") or {}) \
                .get("payload_validation_schema")
            if pvs is None:
                print(f"[MISS] {tag}: payload_validation_schema null")
                issues += 1
            elif isinstance(pvs, dict) and not pvs:
                print(f"[MISS] {tag}: payload_validation_schema empty dict")
                issues += 1
    print(f"\n{issues} semantic gaps")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
