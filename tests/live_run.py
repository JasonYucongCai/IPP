# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""Live run demo — exercise the IPP v0.2.8 API surface end-to-end."""
import json
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ipp.api import (auto_register, execute, execute_channel, summary,
                     audit_verify, audit_read, get_registry)

auto_register()
s = summary()
print(f"nodes registered: {s['total_nodes']}, "
      f"channels: {s['total_channels']}, constructed: {s['constructed']}")

# v0.2.8 — harness internal edge default → supervision (X8/X9)
harness = get_registry().list_channels("platform.harness")
print(f"platform.harness channels: {harness}")
print(f"  internal_topology: "
      f"{get_registry().get_definition('platform.harness').internal_topology.to_dict()}")
r = execute("platform.harness", {"operation": "list_nodes"})
print(f"harness list_nodes: status={r.record.status} "
      f"internal_targets={r.routing.internal_targets}")

# KG op through the guardrail
r = execute("knowledge_graph.kgp", {"operation": "add_node",
                                    "data": {"id": "run-test", "type": "test",
                                             "label": "Run Test"}})
print(f"kg add_node: status={r.record.status} "
      f"checksum={r.record.output_checksum[:12]}... "
      f"rec_hash={r.record.record_hash[:12]}...")

# Tool op through the guardrail
r = execute("tools.mcp", {"operation": "execute",
                          "data": {"tool_name": "current_time", "arguments": {}}})
print(f"tool current_time: status={r.record.status} result={r.output['result']}")

# Persistence op
r = execute("chat_history.persistence", {"operation": "list_projects", "data": {}})
print(f"projects: status={r.record.status} count={len(r.output['projects'])}")

# UI op
r = execute("ui.web", {"operation": "version"})
print(f"ui version: status={r.record.status} ipp={r.output['ipp_version']}")

# v0.2.8 — per-channel dispatch
r = execute_channel("platform.harness", "supervision", {"operation": "watch"})
print(f"harness supervision channel: status={r.record.status} "
      f"channel_id={r.record.channel_id}")

# Audit chain
ok, detail = audit_verify()
print(f"audit chain: {ok} ({detail})")
recs = audit_read(limit=3)
latest = {k: recs[-1][k] for k in ("node_id", "status", "duration_ms", "record_hash")}
print(f"audit records (last 3): {len(recs)}")
print(f"latest record: {json.dumps(latest)}")
print("LIVE RUN OK")
