# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""Validate IPP_v0.2.8_How_It_Works.ipynb — execute every python cell in order.

Runs the notebook's code cells sequentially in a shared namespace so the
notebook can be trusted when the user opens it. Mirrors kernel behaviour:
cells run top-to-bottom, sharing state.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOTEBOOK = ROOT / "documentation" / "IPP_v0.2.8_How_It_Works.ipynb"

sys.path.insert(0, str(ROOT))
import os
os.chdir(ROOT)


def main() -> int:
    nb = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
    python_cells = [c for c in nb["cells"]
                    if c["cell_type"] == "code" and c["source"]]
    ns: dict = {}
    failures = 0
    for i, cell in enumerate(python_cells, 1):
        src = "".join(cell["source"])
        print(f"\n{'='*70}\n>>> executing python cell {i}/{len(python_cells)}\n{'='*70}")
        try:
            t0 = time.monotonic()
            exec(compile(src, f"<notebook-cell-{i}>", "exec"), ns)
            print(f"\n[cell {i} OK — {time.monotonic() - t0:.2f}s]")
        except Exception as exc:
            failures += 1
            import traceback
            traceback.print_exc()
            print(f"\n[cell {i} FAILED: {exc}]")
    print(f"\n{'='*70}\nRESULT: {len(python_cells) - failures}/{len(python_cells)} "
          f"cells executed cleanly")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
