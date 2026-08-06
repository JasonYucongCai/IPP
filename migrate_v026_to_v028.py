# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""migrate_v026_to_v028.py — migrate every ipp.json from v0.2.6 → v0.2.8

The v0.2.8 multi-channel restructure (§2.1 Migration of the spec):

  1. The top-level single ``ipp_object``/``ipp_executor`` pair is
     wrapped into a single-element ``channels`` array with
     channel_id "default".
  2. ``$schema`` / ``ipp_version`` are bumped to 0.2.8.
  3. platform.harness gains a SECOND channel (``supervision``) plus the
     declared internal edge ``default → supervision`` (mode
     non_blocking) — the platform's first intra-node pipeline (§2.5).

Run from the project root:
    python migrate_v026_to_v028.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from ipp.schema import IPP_SCHEMA_URI, IPP_VERSION, validate_definition  # noqa: E402

SKIP_PARTS = ("vscode-main", "codex-main", "claude-code-main",
              "grok-build-main", "node_modules", "__pycache__", ".git")

SUPERVISION_CHANNEL = {
    "channel_id": "supervision",
    "ipp_object": {
        "input": {
            "core_flow": {
                "payload": {
                    "type": "object",
                    "description": "Supervision observation: a copy of a "
                                   "harness directive output delivered via "
                                   "the internal edge default → supervision "
                                   "(Λ3 source: internal).",
                },
                "metadata": {"content_type": "application/json",
                             "encoding": "utf-8"},
                "control_status": {
                    "type": "object",
                    "description": "Supervision coordination state: "
                                   "origin_channel, payload summary, ring "
                                   "buffer size.",
                },
            },
            "accommodation": {
                "routing_addressing": {
                    "source": "platform.harness.default (internal edge)",
                    "destination": "platform.harness.supervision",
                    "internal_to": "supervision",
                    "protocol": "ipp/0.2.8 internal",
                },
                "policies_qos": {"security_clearance": "internal",
                                 "max_latency_ms": 5000},
            },
            "template": {"schema": {"type": "object"}},
        },
        "process": {
            "type": "supervision",
            "description": "Intra-node monitoring channel: records a "
                           "bounded supervision summary (timestamp, origin "
                           "channel, payload keys) into its own state σ_Ω. "
                           "Fed exclusively by the internal edge "
                           "default → supervision (non_blocking, Axiom "
                           "X8); cross-channel state isolation (Axiom O5, "
                           "Theorem 1d).",
            "implementation": "ipp.api (_supervision_handler)",
        },
        "output": {
            "core_flow": {
                "payload": {
                    "type": "object",
                    "description": "Supervision confirmation: "
                                   "{supervised, ring_size, summary}.",
                },
                "metadata": {"content_type": "application/json",
                             "encoding": "utf-8"},
                "control_status": {
                    "type": "object",
                    "description": "ring_size, latest summary.",
                },
            },
            "accommodation": {
                "routing_addressing": {
                    "source": "platform.harness.supervision",
                    "destination": "none (terminal channel)",
                },
                "policies_qos": {"audit_level": "full"},
            },
            "template": {"schema": {"type": "object"}},
        },
    },
    "ipp_executor": {
        "integrity": {
            "checksum_algorithm": "sha256",
            "signature_required": False,
            "verification_endpoint": None,
            "payload_validation_schema": {"type": "object"},
        },
        "policy": {
            "max_cost_per_call_usd": 0.0,
            "max_latency_ms": 5000,
            "rate_limit_rps": 0,
            "security_clearance": "internal",
            "retry_policy": {"max_retries": 1,
                             "backoff_strategy": "exponential"},
        },
        "provenance": {
            "audit_level": "full",
            "log_endpoint": ".ipp_audit/platform.harness.supervision.jsonl",
            "chain_of_custody": True,
        },
        "error_handling": {
            "fallback_nodes": ["platform.harness"],
            "circuit_breaker": {"failure_threshold": 5,
                                "recovery_timeout_ms": 30000},
            "escalation_policy": {"max_escalation_depth": 1,
                                  "escalation_delay_ms": 0},
        },
        "edge_capabilities": {
            "upstream_compatible": [
                {"node_class": "platform", "output_logical_type": "any",
                 "edge_count_range": {"min": 0, "max": 1},
                 "compatibility": "any"}],
            "downstream_compatible": [],
            "routing_modes": ["unicast"],
            "constraint_envelope": {
                "max_parallel_edges": 1,
                "acknowledgment": "optional",
                "backpressure_modes": ["buffer"],
                "resolution_policy": "constructor_resolved",
            },
        },
    },
}

HARNESS_INTERNAL_TOPOLOGY = {
    "edges": [
        {
            "from": {"channel_id": "default", "port": "output"},
            "to": {"channel_id": "supervision", "port": "input"},
            "mode": "non_blocking",
        }
    ]
}


def migrate_file(path: Path) -> None:
    """Wrap the single pair into channels and bump the version."""
    data = json.loads(path.read_text(encoding="utf-8"))
    node_id = data.get("node_id", "?")
    if "channels" in data:
        print(f"  {path.name} ({node_id}): already v0.2.8 — skip")
        return
    if "ipp_object" not in data or "ipp_executor" not in data:
        print(f"  {path.name} ({node_id}): legacy layout without pair — skip")
        return
    channels = [{
        "channel_id": "default",
        "ipp_object": data.pop("ipp_object"),
        "ipp_executor": data.pop("ipp_executor"),
    }]
    data["channels"] = channels
    if node_id == "platform.harness":
        data["channels"].append(SUPERVISION_CHANNEL)
        data["internal_topology"] = HARNESS_INTERNAL_TOPOLOGY
    data["$schema"] = IPP_SCHEMA_URI
    data["ipp_version"] = IPP_VERSION
    errors = validate_definition(data)
    if errors:
        raise ValueError(f"{path}: migrated file invalid — {errors}")
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    n = len(data["channels"])
    print(f"  {path.name} ({node_id}): migrated → v0.2.8, {n} channels")


def main() -> int:
    files = sorted(p for p in ROOT.rglob("ipp.json") if p.is_file()
                   and not any(part in SKIP_PARTS for part in p.parts))
    print(f"migrating {len(files)} ipp.json files → v0.2.8")
    done = 0
    for f in files:
        try:
            migrate_file(f)
            done += 1
        except Exception as exc:
            print(f"  FAILED {f}: {exc}")
    print(f"done: {done}/{len(files)} files migrated")
    return 0 if done == len(files) else 1


if __name__ == "__main__":
    sys.exit(main())
