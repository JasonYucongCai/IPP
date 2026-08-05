# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""Live run demo — exercise the IPP v0.2.2 API surface end-to-end."""
import json
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ipp.api import (auto_register, execute, summary, audit_verify, audit_read)

auto_register()
s = summary()
print(f"nodes registered: {s['total_nodes']}, constructed: {s['constructed']}")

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

# Audit chain
ok, detail = audit_verify()
print(f"audit chain: {ok} ({detail})")
recs = audit_read(limit=3)
latest = {k: recs[-1][k] for k in ("node_id", "status", "duration_ms", "record_hash")}
print(f"audit records (last 3): {len(recs)}")
print(f"latest record: {json.dumps(latest)}")
print("LIVE RUN OK")
