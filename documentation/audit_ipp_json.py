# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""Audit every ipp.json against the full v0.2.8 schema (field completeness)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_PARTS = ("vscode-main", "codex-main", "claude-code-main",
              "grok-build-main", "node_modules", "__pycache__", ".git")

SCHEMA_KEYS = {
    "ipp_object": {
        "input": {"core_flow": ["payload", "metadata", "control_status"],
                  "accommodation": ["routing_addressing", "policies_qos"],
                  "template": None},
        "process": ["type", "description"],
        "output": {"core_flow": ["payload", "metadata", "control_status"],
                   "accommodation": ["routing_addressing", "policies_qos"],
                   "template": None},
    },
    "ipp_executor": {
        "integrity": ["checksum_algorithm", "signature_required",
                      "verification_endpoint", "payload_validation_schema"],
        "policy": ["max_cost_per_call_usd", "max_latency_ms",
                   "rate_limit_rps", "security_clearance", "retry_policy"],
        "provenance": ["audit_level", "log_endpoint", "chain_of_custody"],
        "error_handling": ["fallback_nodes", "circuit_breaker",
                           "escalation_policy"],
        "edge_capabilities": ["upstream_compatible", "downstream_compatible",
                              "routing_modes", "constraint_envelope"],
    },
}


def audit_file(path: Path) -> list[str]:
    issues: list[str] = []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"unparseable: {exc}"]
    if data.get("ipp_version") != "0.2.8":
        issues.append("ipp_version != 0.2.8")
    if not str(data.get("$schema", "")).endswith("/v0.2.8/schema.json"):
        issues.append("$schema != v0.2.8")
    chans = data.get("channels")
    if not isinstance(chans, list) or not chans:
        return issues + ["no channels array"]
    ids = [c.get("channel_id") for c in chans]
    if len(ids) != len(set(ids)):
        issues.append("duplicate channel_ids")
    for ci, c in enumerate(chans):
        tag = f"ch[{ci}]"
        o = c.get("ipp_object")
        if not isinstance(o, dict):
            issues.append(f"{tag}: missing ipp_object")
            continue
        for key, sub in SCHEMA_KEYS["ipp_object"].items():
            if key not in o:
                issues.append(f"{tag}: ipp_object missing '{key}'")
                continue
            if isinstance(sub, dict):
                for pname, pkeys in sub.items():
                    p = o[key].get(pname, {})
                    if not isinstance(p, dict):
                        issues.append(f"{tag}: {key}.{pname} not object")
                        continue
                    if pkeys:
                        for k in pkeys:
                            if k not in p:
                                issues.append(f"{tag}: {key}.{pname} missing '{k}'")
            elif sub:
                for k in sub:
                    if k not in o[key]:
                        issues.append(f"{tag}: {key} missing '{k}'")
        e = c.get("ipp_executor")
        if not isinstance(e, dict):
            issues.append(f"{tag}: missing ipp_executor")
            continue
        for key, sub in SCHEMA_KEYS["ipp_executor"].items():
            if key not in e:
                issues.append(f"{tag}: ipp_executor missing '{key}'")
                continue
            for k in sub:
                if k not in e[key]:
                    issues.append(f"{tag}: {key} missing '{k}'")
        ec = e.get("edge_capabilities") or {}
        ce = ec.get("constraint_envelope") or {}
        for k in ("max_parallel_edges", "acknowledgment",
                  "backpressure_modes", "resolution_policy"):
            if k not in ce:
                issues.append(f"{tag}: constraint_envelope missing '{k}'")
        for grp in ("upstream_compatible", "downstream_compatible"):
            for cls in ec.get(grp, []) or []:
                for k in ("node_class", "edge_count_range", "compatibility"):
                    if k not in cls:
                        issues.append(f"{tag}: {grp} class missing '{k}'")
                ecr = cls.get("edge_count_range")
                if not isinstance(ecr, dict) or "min" not in ecr or "max" not in ecr:
                    issues.append(f"{tag}: {grp} edge_count_range malformed")
    # internal_topology validity
    topo = data.get("internal_topology")
    if topo is not None:
        if "edges" not in topo:
            issues.append("internal_topology missing 'edges'")
    return issues


def main() -> int:
    files = sorted(p for p in ROOT.rglob("ipp.json") if p.is_file()
                   and not any(part in SKIP_PARTS for part in p.parts))
    bad = 0
    for f in files:
        issues = audit_file(f)
        nid = "?"
        try:
            nid = json.loads(f.read_text(encoding="utf-8")).get("node_id", "?")
        except Exception:
            pass
        if issues:
            bad += 1
            print(f"[FAIL] {nid:28s} {f.relative_to(ROOT)}")
            for i in issues:
                print(f"         - {i}")
        else:
            print(f"[OK]   {nid:28s} {f.relative_to(ROOT)}")
    print(f"\n{len(files) - bad}/{len(files)} files fully conformant")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
