# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tests/test_ipp_platform.py — IPP v0.2.8 Platform Verification Suite

Verifies the complete IPP v0.2.8 realization of the Codex Local platform:

  1. Formal validation — every IPP Json File conforms to the v0.2.8 schema
     (§2, §9) — the ``channels`` array, per-channel edge_capabilities
     (K_τ), Invariant I9 (no concrete external topology in F), and the
     internal-topology rules R1–R4 (I15/I16 — port-level DAG)
  2. Auto-registration — all nodes discovered by the decentralized registry
  3. Construction     — the IPP Constructor Γ produces ({Ω_k, Ξ_k}, E_int)
     for every node — Step 5 topology resolution against the graph
     context 𝒢 (I10) and built-in τ*_k in each Ξ_k (Axiom X5/X6)
  3g. Multi-channel pipeline — a purpose-built two-channel node with
     blocking internal edges (spec §2.5 pipeline loop, I15/I17)
  3h. Internal flow control — Axiom X8: blocking (with θ timeout →
     internal_timeout), non_blocking, callback; X9 provenance records
  4. Execution        — real operations through each Executor's guardrail
     envelope: ι_pre → π → [Ω] → ι_post → ρ → τ*_dispatch (§5.5)
  5. Guardrail enforcement — integrity, policy (rate limit, schema,
     clearance), provenance (audit chain), error domain (circuit breaker,
     retry), topology (τ*)
  6. Self-improvement — hot_swap re-invokes Γ (I4/I5, §8.3 recall)
  6b. Channel ops      — add_channel / remove_channel / recall_internal
     (§6.3, §8.3)
  7. Audit completeness (I6 / X3 / X9) — hash-chain verification incl.
     internal-edge traversal records
  8. Migration — μ : F_2.2 → F_2.8, μ : F_2.3 → F_2.8 and
     μ : F_2.6 → F_2.8 (§9, §2.1 Migration)
  9. Graph context 𝒢 + topology resolution (I10) + re-wiring (I11)
  9b. Harness supervision channel — the platform's declared internal
     edge default → supervision (non_blocking, X8/X9)

Run:  python tests/test_ipp_platform.py
"""

import sys
import os
import json
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Console encoding — the suite prints unicode math symbols (Γ, Ω, Ξ)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

import ipp
from ipp import api as ipp_api
from ipp.schema import (discover_ipp_files, validate_definition,
                        validate_internal_topology, load_definition_file,
                        migrate_v022, migrate_v023, migrate_v026)
from ipp.datatypes import (ExecutionContext, IPPDefinition, InternalTopology,
                           RealizedTopology, compute_checksum)

PASS, FAIL = 0, 0

EXPECTED_NODES = {
    "platform.harness",
    "agents.acp", "agents.copilot", "agents.codex", "agents.grok",
    "agents.claude",
    "llms.api", "llms.deepseek", "llms.grok",
    "tools.mcp", "tools.copilot", "tools.codex", "tools.grok",
    "tools.claude",
    "mcp.client", "knowledge_graph.kgp", "chat_history.persistence",
    "ui.web", "reference.rp",
}

IPP_028_SCHEMA = "https://ipp-spec.org/v0.2.8/schema.json"


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}  {detail}")


def channel_dict(node_id: str, channel_id: str = "default",
                 process: str = "test process",
                 log_endpoint: str = "") -> dict:
    """A minimal well-formed channel declaration for purpose-built tests."""
    return {
        "channel_id": channel_id,
        "ipp_object": {
            "input": {"core_flow": {"payload": {"type": "object"},
                                    "metadata": {}, "control_status": {}},
                      "accommodation": {"routing_addressing": {},
                                        "policies_qos": {}},
                      "template": {"schema": {"type": "object"}}},
            "process": {"type": "test", "description": process},
            "output": {"core_flow": {"payload": {"type": "object"},
                                     "metadata": {}, "control_status": {}},
                       "accommodation": {"routing_addressing": {},
                                         "policies_qos": {}},
                       "template": {"schema": {}}},
        },
        "ipp_executor": {
            "integrity": {"checksum_algorithm": "sha256",
                          "signature_required": False,
                          "verification_endpoint": None,
                          "payload_validation_schema": {"type": "object"}},
            "policy": {"max_cost_per_call_usd": 0.0, "max_latency_ms": 30000,
                       "rate_limit_rps": 0, "security_clearance": "internal",
                       "retry_policy": {"max_retries": 0,
                                        "backoff_strategy": "constant"}},
            "provenance": {"audit_level": "full",
                           "log_endpoint": log_endpoint,
                           "chain_of_custody": True},
            "error_handling": {"fallback_nodes": [],
                               "circuit_breaker": {"failure_threshold": 5,
                                                   "recovery_timeout_ms": 30000},
                               "escalation_policy": {"max_escalation_depth": 1,
                                                     "escalation_delay_ms": 0}},
            "edge_capabilities": {
                "upstream_compatible": [
                    {"node_class": "any", "output_logical_type": "any",
                     "edge_count_range": {"min": 0, "max": 8},
                     "compatibility": "any"}],
                "downstream_compatible": [
                    {"node_class": "any", "input_logical_type": "any",
                     "edge_count_range": {"min": 0, "max": 8},
                     "compatibility": "any"}],
                "routing_modes": ["unicast", "multicast", "broadcast"],
                "constraint_envelope": {
                    "max_parallel_edges": 8, "acknowledgment": "optional",
                    "backpressure_modes": ["buffer", "block"],
                    "resolution_policy": "constructor_resolved"},
            },
        },
    }


# ══════════════════════════════════════════════════════════════════════════════
# 1. Formal validation of every IPP Json File (§2 / §9)
# ══════════════════════════════════════════════════════════════════════════════

def test_json_validation():
    print("\n[1] IPP Json File formal validation (spec §2, §9)")
    files = discover_ipp_files(ROOT)
    check(f"{len(files)} ipp.json files discovered", len(files) >= 19)
    node_ids = set()
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        errors = validate_definition(data)
        check(f"{f.relative_to(ROOT)} valid", not errors, "; ".join(errors))
        check(f"  {data['node_id']} is v0.2.8",
              data.get("ipp_version") == "0.2.8"
              and data.get("$schema") == IPP_028_SCHEMA
              and isinstance(data.get("channels"), list)
              and len(data["channels"]) >= 1)
        check(f"  {data['node_id']}: channels well-formed (§1.2)",
              all("channel_id" in c and "ipp_object" in c
                  and "ipp_executor" in c
                  for c in data.get("channels", [])))
        ch_ids = [c["channel_id"] for c in data.get("channels", [])]
        check(f"  {data['node_id']}: channel_ids unique",
              len(ch_ids) == len(set(ch_ids)))
        check(f"  {data['node_id']}: no concrete topology in F (I9)",
              all("edge_topology" not in c.get("ipp_executor", {})
                  and "upstream" not in c.get("ipp_executor", {})
                  .get("edge_capabilities", {})
                  and "downstream" not in c.get("ipp_executor", {})
                  .get("edge_capabilities", {})
                  and "routing_rules" not in c.get("ipp_executor", {})
                  .get("edge_capabilities", {})
                  and "edge_constraints" not in c.get("ipp_executor", {})
                  .get("edge_capabilities", {})
                  for c in data.get("channels", [])))
        ec = data.get("channels", [{}])[0].get("ipp_executor", {}) \
            .get("edge_capabilities", {})
        check(f"  {data['node_id']}: K_τ well-formed (§2.3)",
              "upstream_compatible" in ec
              and "downstream_compatible" in ec
              and "routing_modes" in ec
              and "constraint_envelope" in ec
              and "max_parallel_edges" in ec.get("constraint_envelope", {})
              and "resolution_policy" in ec.get("constraint_envelope", {}))
        node_ids.add(data["node_id"])
    check("node_ids unique", len(node_ids) == len(files))
    check("all expected nodes present", EXPECTED_NODES <= node_ids,
          f"missing: {EXPECTED_NODES - node_ids}")
    harness = json.loads((ROOT / "ipp.json").read_text(encoding="utf-8"))
    check("platform.harness declares internal_topology (§2.5)",
          "internal_topology" in harness
          and len(harness["internal_topology"]["edges"]) == 1)
    edge = harness["internal_topology"]["edges"][0]
    check("internal edge default → supervision (R1/R2/R3)",
          edge["from"]["channel_id"] == "default"
          and edge["from"]["port"] == "output"
          and edge["to"]["channel_id"] == "supervision"
          and edge["to"]["port"] == "input"
          and edge["mode"] == "non_blocking")


def test_internal_topology_rules():
    print("\n[1b] Internal topology validity rules (R1–R4, I15/I16)")
    base = {
        "node_id": "test.topology", "$schema": IPP_028_SCHEMA,
        "ipp_version": "0.2.8",
        "channels": [channel_dict("test.topology", "a"),
                     channel_dict("test.topology", "b")],
    }
    good = dict(base)
    good["internal_topology"] = {"edges": [
        {"from": {"channel_id": "a", "port": "output"},
         "to": {"channel_id": "b", "port": "input"},
         "mode": "blocking", "timeout_ms": 30000}]}
    check("valid blocking edge passes R1–R4",
          validate_definition(good) == [],
          str(validate_definition(good)))

    # R1 — port direction (I16)
    bad_r1 = dict(base)
    bad_r1["internal_topology"] = {"edges": [
        {"from": {"channel_id": "a", "port": "input"},
         "to": {"channel_id": "b", "port": "input"},
         "mode": "blocking"}]}
    errs = validate_definition(bad_r1)
    check("R1: from.port must be output",
          any("R1" in e for e in errs), str(errs))

    # R2 — distinct channels
    bad_r2 = dict(base)
    bad_r2["internal_topology"] = {"edges": [
        {"from": {"channel_id": "a", "port": "output"},
         "to": {"channel_id": "a", "port": "input"},
         "mode": "blocking"}]}
    errs = validate_definition(bad_r2)
    check("R2: edge must connect distinct channels",
          any("R2" in e for e in errs), str(errs))

    # R3 — channel references exist
    bad_r3 = dict(base)
    bad_r3["internal_topology"] = {"edges": [
        {"from": {"channel_id": "a", "port": "output"},
         "to": {"channel_id": "ghost", "port": "input"},
         "mode": "blocking"}]}
    errs = validate_definition(bad_r3)
    check("R3: unknown channel reference rejected",
          any("R3" in e for e in errs), str(errs))

    # R4 — pipeline loop (spec §2.5) is a VALID port-level DAG
    loop = dict(base)
    loop["internal_topology"] = {"edges": [
        {"from": {"channel_id": "a", "port": "output"},
         "to": {"channel_id": "b", "port": "input"},
         "mode": "blocking", "timeout_ms": 30000},
        {"from": {"channel_id": "b", "port": "output"},
         "to": {"channel_id": "a", "port": "input"},
         "mode": "blocking", "timeout_ms": 30000}]}
    check("R4: pipeline loop (a→b, b→a) is a valid DAG (§2.5)",
          validate_definition(loop) == [],
          str(validate_definition(loop)))

    # invalid flow mode
    bad_mode = dict(base)
    bad_mode["internal_topology"] = {"edges": [
        {"from": {"channel_id": "a", "port": "output"},
         "to": {"channel_id": "b", "port": "input"},
         "mode": "teleport"}]}
    errs = validate_definition(bad_mode)
    check("flow mode must be in {blocking, non_blocking, callback}",
          any("mode" in e for e in errs), str(errs))


# ══════════════════════════════════════════════════════════════════════════════
# 2. Auto-registration + discovery
# ══════════════════════════════════════════════════════════════════════════════

SCHEMA_TREE = {
    "ipp_object": {
        "input": {"core_flow": ["payload", "metadata", "control_status"],
                  "accommodation": ["routing_addressing", "policies_qos"],
                  "template": ["schema"]},
        "process": ["type", "description"],
        "output": {"core_flow": ["payload", "metadata", "control_status"],
                    "accommodation": ["routing_addressing", "policies_qos"],
                    "template": ["schema"]},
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


def _walk_tree(block: dict, tree: dict, tag: str) -> list[str]:
    """Full-property walk: every key the schema declares must be present
    (strict completeness, not just schema-required)."""
    issues: list[str] = []
    for key, sub in tree.items():
        if key not in block:
            issues.append(f"{tag} missing '{key}'")
            continue
        if isinstance(sub, dict):
            for pname, pkeys in sub.items():
                p = block[key].get(pname, {})
                if not isinstance(p, dict):
                    issues.append(f"{tag}.{key}.{pname} not an object")
                    continue
                for k in pkeys:
                    if k not in p:
                        issues.append(f"{tag}.{key}.{pname} missing '{k}'")
        else:
            for k in sub:
                if k not in block[key]:
                    issues.append(f"{tag}.{key} missing '{k}'")
    return issues


def test_json_strict_completeness():
    print("\n[1c] Strict JSON completeness — every schema-declared field")
    files = discover_ipp_files(ROOT)
    clean = True
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        nid = data["node_id"]
        for ci, c in enumerate(data.get("channels", [])):
            tag = f"{nid}/ch[{ci}]"
            issues = _walk_tree(c.get("ipp_object") or {},
                                SCHEMA_TREE["ipp_object"], f"{tag}.obj")
            issues += _walk_tree(c.get("ipp_executor") or {},
                                 SCHEMA_TREE["ipp_executor"], f"{tag}.ex")
            ec = (c.get("ipp_executor") or {}).get("edge_capabilities") or {}
            ce = ec.get("constraint_envelope") or {}
            for k in ("max_parallel_edges", "acknowledgment",
                      "backpressure_modes", "resolution_policy"):
                if k not in ce:
                    issues.append(f"{tag}.constraint_envelope missing '{k}'")
            for grp in ("upstream_compatible", "downstream_compatible"):
                for cls in ec.get(grp, []) or []:
                    for k in ("node_class", "edge_count_range",
                              "compatibility"):
                        if k not in cls:
                            issues.append(f"{tag}.{grp} class missing '{k}'")
                    ecr = cls.get("edge_count_range")
                    if not isinstance(ecr, dict) or "min" not in ecr \
                            or "max" not in ecr:
                        issues.append(f"{tag}.{grp} edge_count_range broken")
            rp = ((c.get("ipp_executor") or {}).get("policy") or {}) \
                .get("retry_policy")
            if not isinstance(rp, dict) or "max_retries" not in rp \
                    or "backoff_strategy" not in rp:
                issues.append(f"{tag}.retry_policy incomplete")
            cb = ((c.get("ipp_executor") or {}).get("error_handling") or {}) \
                .get("circuit_breaker")
            if not isinstance(cb, dict) or "failure_threshold" not in cb \
                    or "recovery_timeout_ms" not in cb:
                issues.append(f"{tag}.circuit_breaker incomplete")
            ep = ((c.get("ipp_executor") or {}).get("error_handling") or {}) \
                .get("escalation_policy")
            if not isinstance(ep, dict) or "max_escalation_depth" not in ep \
                    or "escalation_delay_ms" not in ep:
                issues.append(f"{tag}.escalation_policy incomplete")
            pvs = ((c.get("ipp_executor") or {}).get("integrity") or {}) \
                .get("payload_validation_schema")
            if not isinstance(pvs, dict) or not pvs:
                issues.append(f"{tag}.payload_validation_schema empty")
            for pname in ("input", "output"):
                tmpl = ((c.get("ipp_object") or {}).get(pname) or {}) \
                    .get("template") or {}
                sch = tmpl.get("schema")
                if not isinstance(sch, dict) or not sch:
                    issues.append(f"{tag}.{pname}.template.schema empty")
            if issues:
                clean = False
                print(f"  [FAIL] {tag}: {'; '.join(issues[:4])}")
    check("all files strictly complete (§2/§9 full tree)", clean)


# ══════════════════════════════════════════════════════════════════════════════
# 2. Auto-registration + discovery
# ══════════════════════════════════════════════════════════════════════════════

def test_registration():
    print("\n[2] Decentralized registration & discovery (spec §7.3)")
    ipp_api.reset()
    count = ipp_api.auto_register(ROOT)
    nodes = ipp_api.list_nodes()
    check(f"{count} json files processed", count >= 19)
    check(f"registry lists {len(nodes)} nodes", len(nodes) >= 19)
    for folder, prefix in [("agents", "agents."), ("LLMs", "llms."),
                           ("tools", "tools."), ("chat_history", "chat_history."),
                           ("knowledge_graph", "knowledge_graph."),
                           ("ui", "ui."), ("mcp", "mcp."),
                           ("reference", "reference.")]:
        ids = ipp_api.get_registry().get_node_ids_by_folder(folder)
        check(f"{folder}/ registered ({len(ids)} nodes)", len(ids) >= 1
              and all(n.startswith(prefix) for n in ids), str(ids))
    # v0.2.8 — harness is a multi-channel node
    check("platform.harness registers 2 channels",
          sorted(ipp_api.get_registry().list_channels("platform.harness"))
          == ["default", "supervision"])


# ══════════════════════════════════════════════════════════════════════════════
# 3. Construction — Γ produces ({Ω_k, Ξ_k}, E_int) for every node (§8)
# ══════════════════════════════════════════════════════════════════════════════

def test_construction():
    print("\n[3] IPP Constructor Γ → ({Ω_k, Ξ_k}) for every node")
    for node_id in ipp_api.list_nodes():
        node = ipp_api.construct(node_id)
        ex = node.executor
        check(f"construct({node_id}) → linked pair",
              node.node_id == node_id and ex is not None
              and ex.object is node)
        check(f"  {node_id}: enforcement config loaded",
              ex.checksum_algorithm in ("sha256", "sha512", "blake3")
              and ex.audit_level in ("none", "summary", "full")
              and ex.max_retries >= 0)
        check(f"  {node_id}: capability space K_τ loaded",
              hasattr(ex.capability_space, "upstream_compatible")
              and hasattr(ex.capability_space, "downstream_compatible")
              and ex.capability_space.constraint_envelope.max_parallel_edges >= 1)
        check(f"  {node_id}: realized topology τ* built-in (I10)",
              ex.realized_topology is not None
              and isinstance(ex.realized_topology, RealizedTopology)
              and ex.realized_topology.downstream is not None)
        check(f"  {node_id}: per-channel peer set (I12–I14)",
              len(ipp_api.get_registry().list_channels(node_id)) >= 1)


def test_folder_executor_surfaces():
    print("\n[3b] Per-folder IPP executor surfaces")
    surfaces = {
        "agents": ("agents", ("ipp_definition", "ipp_executor",
                              "execute_ipp", "register_ipp")),
        "tools": ("tools", ("ipp_definition", "ipp_executor",
                            "execute_ipp", "register_ipp")),
        "LLMs": ("LLMs", ("ipp_definition", "ipp_executor",
                          "execute_ipp", "register_ipp")),
        "knowledge_graph": ("knowledge_graph", ("ipp_definition",
                                                "ipp_executor",
                                                "execute_ipp",
                                                "register_ipp")),
        "chat_history": ("chat_history", ("ipp_definition", "ipp_executor",
                                          "execute_ipp", "register_ipp")),
        "mcp": ("mcp", ("ipp_definition", "ipp_executor",
                        "execute_ipp", "register_ipp")),
        "ui": ("ui", ("ipp_definition", "ipp_executor",
                      "execute_ipp", "register_ipp")),
        "reference": ("reference", ("ipp_definition", "ipp_executor",
                                    "execute_ipp", "register_ipp")),
    }
    for folder, (mod, names) in surfaces.items():
        module = __import__(mod, fromlist=list(names))
        for name in names:
            check(f"{mod}.{name} exposed", callable(getattr(module, name)))
        check(f"{folder}: ipp_definition node_id matches json",
              module.ipp_definition().node_id in
              {n for n in ipp_api.list_nodes()})
        check(f"{folder}: ipp_executor constructs",
              module.ipp_executor().node_id in ipp_api.list_nodes())


def test_folder_ipp_objects():
    print("\n[3c] Folder IPP Objects — constructed from ipp.json (§7.4)")
    cases = [
        ("agents.copilot", "agents.copilot.ipp_object", "engine_info"),
        ("agents.codex", "agents.codex.ipp_object", "engine_info"),
        ("agents.grok", "agents.grok.ipp_object", "engine_info"),
        ("agents.claude", "agents.claude.ipp_object", "engine_info"),
        ("llms.deepseek", "LLMs.deepseek.ipp_object", "provider_info"),
        ("llms.grok", "LLMs.grok.ipp_object", "provider_info"),
        ("tools.copilot", "tools.copilot.ipp_object", "list_tools"),
        ("tools.codex", "tools.codex.ipp_object", "list_tools"),
        ("tools.grok", "tools.grok.ipp_object", "list_tools"),
        ("tools.claude", "tools.claude.ipp_object", "list_tools"),
    ]
    for node_id, mod, op in cases:
        module = __import__(mod, fromlist=["get_ipp_object"])
        obj = module.get_ipp_object()
        check(f"{node_id}: IPP Object constructed from ipp.json",
              obj.node_id == node_id
              and obj.definition.node_id == node_id
              and obj.executor.node_id == node_id,
              str(obj.definition.node_id))
        check(f"  executor enforces all four domains (ι π ρ ε)",
              set(obj.enforcements()) ==
              {"integrity", "policy", "provenance", "error_handling"})
        check(f"  registry dispatches through folder executor",
              ipp_api.get_registry().get_executor(node_id) is obj.executor)
        r = obj.execute({"operation": op})
        check(f"  execute({op}) through guardrail envelope",
              r.ok and r.record.status == "success"
              and r.record.node_id == node_id,
              str(r.record.status))
        check(f"  audit record chained + checksummed",
              bool(r.record.record_hash) and bool(r.record.output_checksum))


def test_independence():
    print("\n[3d] Object-Executor independence (Theorem 1 — Ω ⊥ Ξ)")
    # Purpose-built pairs — leaves the registered topology untouched
    base = load_definition_file(ROOT / "knowledge_graph" / "ipp.json").to_dict()
    for tag in ["agents.claude", "knowledge_graph.kgp", "llms.api"]:
        defn = dict(base)
        defn["node_id"] = f"test.indep.{tag}"
        obj, ex = ipp_api.get_constructor().construct(
            IPPDefinition.from_dict(defn),
            lambda p, c: {"ok": True})
        # Lifecycle: independent state machines (Theorem 2.1)
        obj.drain()
        check(f"{tag}: Ω lifecycle independent of Ξ",
              obj.state == "draining" and ex.state == "active")
        obj.destroy()
        check(f"{tag}: Ω retired while Ξ stays active",
              obj.state == "retired" and ex.state == "active")
        # State disjointness (Theorem 2.2)
        check(f"{tag}: Σ_Ω ∩ Σ_Ξ = ∅",
              not any(k in ex.snapshot() for k in
                      ("counters", "session_data", "learned_params")))


def test_subnode_execution():
    print("\n[3e] Engine/provider/toolset nodes — real execution (not delegation)")
    r = ipp_api.execute("agents.claude", {"operation": "engine_info"})
    check("agents.claude engine_info (real executor)", r.ok
          and r.output["engine_info"]["id"] == "claude", str(r.output)[:100])
    r = ipp_api.execute("agents.grok", {"operation": "list_tools"})
    check("agents.grok list_tools (real executor)", r.ok
          and r.output["count"] > 0, str(r.output)[:100])
    r = ipp_api.execute("llms.deepseek", {"operation": "provider_info"})
    check("llms.deepseek provider_info (real executor)", r.ok
          and r.output["provider_info"]["id"] == "deepseek",
          str(r.output)[:100])
    r = ipp_api.execute("tools.grok", {"operation": "list_tools"})
    check("tools.grok list_tools (real executor)", r.ok
          and r.output["count"] > 0, str(r.output)[:100])


def test_routing_topology():
    print("\n[3f] Router topology — folder nodes route to leaf nodes (τ)")
    r = ipp_api.execute("agents.acp", {"operation": "engine_info",
                                       "data": {"engine_id": "claude"}})
    check("agents.acp routes engine_info → agents.claude", r.ok
          and r.output["engine_info"]["id"] == "claude")
    r = ipp_api.execute("agents.acp", {"operation": "list_engines"})
    check("agents.acp aggregates 4 engines", r.ok
          and len(r.output["engines"]) == 4)
    r = ipp_api.execute("llms.api", {"operation": "provider_info",
                                     "data": {"provider_id": "deepseek"}})
    check("llms.api routes provider_info → llms.deepseek", r.ok
          and r.output["provider_info"]["id"] == "deepseek")
    r = ipp_api.execute("llms.api", {"operation": "list_providers"})
    check("llms.api aggregates 3 providers", r.ok
          and len(r.output["providers"]) == 3)
    r = ipp_api.execute("tools.mcp", {"operation": "tool_info",
                                      "data": {"tool_name": "current_time"}})
    check("tools.mcp routes current_time → tools.codex", r.ok
          and r.output["tool_info"]["function"]["name"] == "current_time")
    r = ipp_api.execute("tools.mcp", {"operation": "tool_info",
                                      "data": {"tool_name": "image_gen"}})
    check("tools.mcp routes image_gen → tools.grok", r.ok
          and r.output["tool_info"]["function"]["name"] == "image_gen")
    r = ipp_api.execute("tools.mcp", {"operation": "execute",
                                      "data": {"tool_name": "current_time",
                                               "arguments": {}}})
    check("tools.mcp execute routed through guardrail", r.ok
          and r.record.status == "success")
    r = ipp_api.execute("tools.claude", {"operation": "execute",
                                         "data": {"tool_name": "image_gen",
                                                  "arguments": {}}})
    check("tools.claude scoping → graceful fallback",
          r.record.status == "fallback"
          and "tools.copilot" in r.record.fallback_path,
          r.record.status)
    from agents import resolve_engine
    from LLMs import get_provider
    eng = resolve_engine("claude", mode="agent", preset="claude-full")
    check("agents.resolve_engine routes to folder executor",
          type(eng).__name__ == "ClaudeEngine", type(eng).__name__)
    prov = get_provider("deepseek")
    check("LLMs.get_provider routes to folder executor",
          type(prov).__name__ == "DeepSeekProvider", type(prov).__name__)


# ══════════════════════════════════════════════════════════════════════════════
# 3g. Multi-channel construction + internal edge topology (§1.2, §2.5, I15)
# ══════════════════════════════════════════════════════════════════════════════

def test_multi_channel_pipeline():
    print("\n[3g] Multi-channel node with blocking internal edges (§2.5)")
    state = {"a_calls": 0, "b_calls": 0}
    tmp_a = tempfile.mktemp(suffix=".jsonl")
    tmp_b = tempfile.mktemp(suffix=".jsonl")

    def handler_a(p, c):
        state["a_calls"] += 1
        depth = p.get("depth", 0)
        if depth >= 3:
            # pipeline termination — R* routes to no internal target
            return {"done": True, "depth": depth, "internal_route": []}
        return {"value": depth + 1, "depth": depth + 1}

    def handler_b(p, c):
        state["b_calls"] += 1
        return {"value": p.get("value", 0) + 10, "depth": p.get("depth", 0)}

    defn = {
        "$schema": IPP_028_SCHEMA, "ipp_version": "0.2.8",
        "node_id": "test.pipeline",
        "channels": [channel_dict("test.pipeline", "ch_a",
                                  log_endpoint=tmp_a),
                     channel_dict("test.pipeline", "ch_b",
                                  log_endpoint=tmp_b)],
        "internal_topology": {"edges": [
            {"from": {"channel_id": "ch_a", "port": "output"},
             "to": {"channel_id": "ch_b", "port": "input"},
             "mode": "blocking", "timeout_ms": 30000},
            {"from": {"channel_id": "ch_b", "port": "output"},
             "to": {"channel_id": "ch_a", "port": "input"},
             "mode": "blocking", "timeout_ms": 30000}]},
    }
    constructor = ipp_api.get_constructor()
    peers, internal = constructor.construct_all(
        IPPDefinition.from_dict(copy_deep(defn)),
        handlers={"ch_a": handler_a, "ch_b": handler_b})
    check("Γ produces 2 channel pairs (|I| = 5 peers)",
          set(peers) == {"ch_a", "ch_b"})
    obj_a, ex_a = peers["ch_a"]
    obj_b, ex_b = peers["ch_b"]
    check("channels are independent objects (Theorem 1b)",
          obj_a is not obj_b and ex_a is not ex_b)
    check("I^out wired for ch_a (1 edge)",
          len(ex_a.realized_topology.internal_out) == 1)
    check("I^out wired for ch_b (1 edge)",
          len(ex_b.realized_topology.internal_out) == 1)
    check("I^in wired for ch_a (1 edge)",
          len(ex_a.realized_topology.internal_in) == 1)
    check("I^in wired for ch_b (1 edge)",
          len(ex_b.realized_topology.internal_in) == 1)
    check("node channel routing table embedded (Step 6)",
          ex_a.channel_executor("ch_b") is ex_b)

    # Execute ch_a: the outer result is ch_a's OWN output; the blocking
    # internal edges carry the pipeline a→b→a→b→a until the depth
    # limit terminates it (X8 request-response semantics).
    result = ex_a.execute({"depth": 0})
    check("source channel output returned (blocking dispatch)",
          result.ok and result.output == {"value": 1, "depth": 1},
          str(result.output))
    check("pipeline loop traversed a→b→a→b→a then terminated (X8)",
          state["a_calls"] == 4 and state["b_calls"] == 3,
          f"a={state['a_calls']} b={state['b_calls']}")
    check("blocking edges completed (internal_targets)",
          all(t["status"] == "completed"
              for t in result.routing.internal_targets),
          str(result.routing.internal_targets))
    # Axiom X9 — traversals recorded on both sides
    ok_chain = True
    for ex in (ex_a, ex_b):
        ok, _ = ex.audit_log.verify()
        ok_chain = ok_chain and ok
        recs = ex.audit_log.read(50)
        traversals = [r for r in recs
                      if r.get("operation") == "internal_dispatch"
                      or r.get("internal_edges")]
        ok_chain = ok_chain and len(traversals) >= 1
    check("X9: internal-edge traversals in both logs + chains verify",
          ok_chain)


# ══════════════════════════════════════════════════════════════════════════════
# 3h. Internal flow control — Axiom X8 (blocking θ / non_blocking / callback)
# ══════════════════════════════════════════════════════════════════════════════

def test_internal_flow_control():
    print("\n[3h] Internal edge flow control (Axiom X8)")

    # ── blocking with timeout θ → internal_timeout ─────────────────────
    def slow_handler(p, c):
        time.sleep(1.5)
        return {"slow": True}

    defn_timeout = {
        "$schema": IPP_028_SCHEMA, "ipp_version": "0.2.8",
        "node_id": "test.timeout",
        "channels": [channel_dict("test.timeout", "src",
                                  log_endpoint=tempfile.mktemp(suffix=".jsonl")),
                     channel_dict("test.timeout", "slow")],
        "internal_topology": {"edges": [
            {"from": {"channel_id": "src", "port": "output"},
             "to": {"channel_id": "slow", "port": "input"},
             "mode": "blocking", "timeout_ms": 300}]},
    }
    constructor = ipp_api.get_constructor()
    peers, _ = constructor.construct_all(
        IPPDefinition.from_dict(copy_deep(defn_timeout)),
        handlers={"src": lambda p, c: {"sent": True},
                  "slow": slow_handler})
    ex_src = peers["src"][1]
    t0 = time.monotonic()
    result = ex_src.execute({"operation": "ping"})
    elapsed = time.monotonic() - t0
    check("blocking edge timed out (θ=300ms) → ε fallback",
          result.routing.internal_targets
          and result.routing.internal_targets[0]["status"] == "timeout"
          and any(g.stage == "internal_dispatch"
                  and g.error_code == "IPP_INTERNAL_TIMEOUT"
                  for g in result.guards),
          f"targets={result.routing.internal_targets}")
    check("timeout honored promptly (< 1s)",
          elapsed < 1.0, f"elapsed={elapsed:.2f}s")
    check("timeout recorded in provenance (X8/X9)",
          any(r.get("operation") == "internal_timeout"
              for r in ex_src.audit_log.read(50)))

    # ── non_blocking — fire and continue ────────────────────────────────
    nb_state = {"b_calls": 0}

    def nb_b(p, c):
        nb_state["b_calls"] += 1
        return {"done": True}

    defn_nb = {
        "$schema": IPP_028_SCHEMA, "ipp_version": "0.2.8",
        "node_id": "test.nonblocking",
        "channels": [channel_dict("test.nonblocking", "a"),
                     channel_dict("test.nonblocking", "b")],
        "internal_topology": {"edges": [
            {"from": {"channel_id": "a", "port": "output"},
             "to": {"channel_id": "b", "port": "input"},
             "mode": "non_blocking"}]},
    }
    peers, _ = constructor.construct_all(
        IPPDefinition.from_dict(copy_deep(defn_nb)),
        handlers={"a": lambda p, c: {"fired": True}, "b": nb_b})
    ex_a = peers["a"][1]
    result = ex_a.execute({"operation": "x"})
    check("non_blocking: source returns immediately (status dispatched)",
          result.ok
          and result.routing.internal_targets[0]["status"] == "dispatched",
          str(result.routing.internal_targets))
    time.sleep(0.4)
    check("non_blocking: target processes asynchronously",
          nb_state["b_calls"] == 1, f"b_calls={nb_state['b_calls']}")

    # ── callback — target invokes the source's callback ─────────────────
    cb_state = {"callback_deliveries": []}

    def cb_a(p, c):
        if c.extras.get("from_callback"):
            cb_state["callback_deliveries"].append(p.get("value"))
            return {"received": True, "internal_route": []}
        return {"request": True}

    def cb_b(p, c):
        return {"value": 42}

    defn_cb = {
        "$schema": IPP_028_SCHEMA, "ipp_version": "0.2.8",
        "node_id": "test.callback",
        "channels": [channel_dict("test.callback", "a",
                                  log_endpoint=tempfile.mktemp(suffix=".jsonl")),
                     channel_dict("test.callback", "b")],
        "internal_topology": {"edges": [
            {"from": {"channel_id": "a", "port": "output"},
             "to": {"channel_id": "b", "port": "input"},
             "mode": "callback"}]},
    }
    peers, _ = constructor.construct_all(
        IPPDefinition.from_dict(copy_deep(defn_cb)),
        handlers={"a": cb_a, "b": cb_b})
    ex_a = peers["a"][1]
    result = ex_a.execute({"operation": "ask"})
    time.sleep(0.4)
    check("callback: source dispatched with callback reference",
          result.ok and result.routing.internal_targets[0]["mode"] == "callback")
    check("callback: target routed result to source input port (X8)",
          cb_state["callback_deliveries"] == [42],
          str(cb_state["callback_deliveries"]))
    check("callback delivery produced a second audited pass",
          len(ex_a.audit_log.read(50)) >= 2)


# ══════════════════════════════════════════════════════════════════════════════
# 4. Execution — real operations through the guardrail envelope (§5.5)
# ══════════════════════════════════════════════════════════════════════════════

def test_knowledge_graph_execution():
    print("\n[4a] knowledge_graph.kgp — real graph operations")
    from knowledge_graph.graph import KnowledgeGraphAPI
    tmp = tempfile.mktemp(suffix=".json")
    _kg = KnowledgeGraphAPI(storage_path=tmp)

    r = ipp_api.execute("knowledge_graph.kgp",
                        {"operation": "add_node",
                         "data": {"id": "ipp", "type": "ipp_test_concept",
                                  "label": "Information Processing Protocol",
                                  "properties": {"version": "0.2.8"}}})
    check("add_node succeeds through guardrail", r.ok and r.record.status == "success")
    check("output checksum attached", len(r.record.output_checksum) == 64)

    r = ipp_api.execute("knowledge_graph.kgp",
                        {"operation": "add_node",
                         "data": {"id": "executor", "type": "ipp_test_component",
                                  "label": "IPP Executor"}})
    r = ipp_api.execute("knowledge_graph.kgp",
                        {"operation": "add_edge",
                         "data": {"source_id": "ipp", "target_id": "executor",
                                  "relation": "constructs"}})
    check("add_edge succeeds", r.ok)

    r = ipp_api.execute("knowledge_graph.kgp",
                        {"operation": "query",
                         "data": {"type": "ipp_test_concept"}})
    check("query by type", r.ok and len(r.output["nodes"]) == 1)

    r = ipp_api.execute("knowledge_graph.kgp",
                        {"operation": "traverse",
                         "data": {"start_id": "ipp", "max_depth": 2}})
    check("traverse finds neighbors", r.ok and len(r.output["nodes"]) == 2)

    r = ipp_api.execute("knowledge_graph.kgp", {"operation": "stats"})
    check("stats", r.ok and r.output["total_nodes"] >= 2
          and r.output["total_edges"] >= 1)

    r = ipp_api.execute("knowledge_graph.kgp",
                        {"operation": "delete_node", "data": {"id": "executor"}})
    check("delete_node", r.ok and r.output["deleted"] is True)


def test_tools_execution():
    print("\n[4b] tools.mcp — real tool dispatch")
    r = ipp_api.execute("tools.mcp", {"operation": "catalog"})
    check("tool catalog", r.ok and r.output["catalog"]["total"] >= 19,
          str(r.output.get("catalog", {}).get("total")))

    r = ipp_api.execute("tools.mcp",
                        {"operation": "execute",
                         "data": {"tool_name": "current_time", "arguments": {}}})
    check("execute current_time", r.ok and isinstance(r.output["result"], str),
          str(r.output.get("result"))[:60])

    r = ipp_api.execute("tools.mcp", {"operation": "list_tools"})
    check("list_tools", r.ok and r.output["count"] >= 19)


def test_llms_execution():
    print("\n[4c] llms.api — provider discovery (no API calls)")
    r = ipp_api.execute("llms.api", {"operation": "list_providers"})
    check("list_providers", r.ok and len(r.output["providers"]) >= 1,
          str(r.output))
    providers = {p["id"] for p in r.output["providers"]}
    check("deepseek provider known", "deepseek" in providers)
    check("openai provider known", "openai" in providers)

    r = ipp_api.execute("llms.api",
                        {"operation": "provider_info",
                         "data": {"provider_id": "deepseek"}})
    check("provider_info deepseek", r.ok and r.output["provider_info"]["available"])
    r = ipp_api.execute("llms.api",
                        {"operation": "provider_info",
                         "data": {"provider_id": "openai"}})
    check("provider_info openai", r.ok and r.output["provider_info"]["id"] == "openai")

    from unittest.mock import patch
    from dotenv import dotenv_values
    from config import Config
    with tempfile.TemporaryDirectory() as directory:
        env_path = Path(directory) / ".env"
        env_path.write_text("OTHER_KEY=unchanged\nOPENAI_API_KEY=old-key\n", encoding="utf-8")
        with patch("config.ENV_PATH", env_path), patch.multiple(
                Config, OPENAI_API_KEY="old-key", OPENAI_BASE_URL="https://api.openai.com/v1",
                OPENAI_MODEL="gpt-4o", LLM_PROVIDER="deepseek",
                LLM_PROTOCOL="chat_completions", _active_model=None):
            Config.save_provider_settings("openai", "", "https://api.openai.com/v1",
                                          "gpt-4o", "chat_completions")
            Config.set_model("gpt-4o-mini")
            stored = dotenv_values(env_path)
            check("provider save preserves unrelated env entries",
                  stored["OTHER_KEY"] == "unchanged" and stored["OPENAI_API_KEY"] == "old-key")
            check("provider and model saved to LLMs env format",
                  stored["LLM_PROVIDER"] == "openai" and
                  stored["OPENAI_MODEL"] == "gpt-4o-mini" and
                  stored["LLM_PROTOCOL"] == "chat_completions")

    from ui.web_server import app
    with app.test_client() as client:
        settings = client.get("/api/providers").get_json()
        check("provider settings mask keys",
              settings["providers"]["deepseek"]["key_configured"] ==
              bool(Config.DEEPSEEK_API_KEY) and "api_key" not in str(settings))
        check("unsupported protocol rejected", client.post("/api/providers", json={
            "provider": "openai", "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o", "protocol": "responses"}).status_code == 400)
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            env_path.write_text("OTHER_KEY=unchanged\n", encoding="utf-8")
            with patch("config.ENV_PATH", env_path), patch.multiple(
                    Config, OPENAI_API_KEY="", OPENAI_BASE_URL="https://api.openai.com/v1",
                    OPENAI_MODEL="gpt-4o", LLM_PROVIDER="deepseek",
                    LLM_PROTOCOL="chat_completions", _active_model=None):
                response = client.post("/api/providers", json={
                    "provider": "openai", "api_key": "test-key-1234",
                    "base_url": "https://api.openai.com/v1", "model": "gpt-4o",
                    "protocol": "chat_completions"})
                check("provider API saves selection in env", response.status_code == 200
                      and dotenv_values(env_path)["OPENAI_API_KEY"] == "test-key-1234"
                      and Config.LLM_PROVIDER == "openai")
                with patch("openai.OpenAI") as sdk:
                    response = client.post("/api/providers/check", json={"provider": "openai"})
                    check("provider API checks saved connection without returning key",
                          response.status_code == 200 and sdk.called
                          and "test-key-1234" not in response.get_data(as_text=True))

        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            env_path.write_text("OTHER_KEY=unchanged\n", encoding="utf-8")
            with patch("config.ENV_PATH", env_path), patch.multiple(
                    Config, DEEPSEEK_API_KEY="first-test-key", DEEPSEEK_MODEL="deepseek-v4-flash",
                    LLM_PROVIDER="deepseek", LLM_ACTIVE_PROFILE="", _active_model=None):
                data = {"name": "Second DeepSeek", "provider": "deepseek",
                        "api_key": "second-test-key", "base_url": "https://api.deepseek.com",
                        "model": "deepseek-v4-pro", "protocol": "chat_completions"}
                created = client.post("/api/profiles", json=data)
                profile_id = created.get_json()["id"]
                listed = client.get("/api/profiles").get_json()
                check("multiple DeepSeek API profiles remain independent",
                      created.status_code == 201 and len(listed["profiles"]) == 2
                      and Config.get_profile("deepseek-default")["api_key"] == "first-test-key"
                      and Config.get_profile(profile_id)["api_key"] == "second-test-key")
                check("profile API masks every saved key",
                      "first-test-key" not in str(listed) and
                      "second-test-key" not in str(listed) and
                      "api_key" not in str(listed))
                data.update({"name": "Work DeepSeek", "api_key": ""})
                edited = client.put("/api/profiles/" + profile_id, json=data)
                check("edit retains saved key when left blank", edited.status_code == 200
                      and Config.get_profile(profile_id)["name"] == "Work DeepSeek"
                      and Config.get_profile(profile_id)["api_key"] == "second-test-key")
                activated = client.post("/api/profiles/" + profile_id + "/activate")
                check("Use switches actual DeepSeek credentials", activated.status_code == 200
                      and Config.DEEPSEEK_API_KEY == "second-test-key"
                      and dotenv_values(env_path)["LLM_ACTIVE_PROFILE"] == profile_id)
                check("active profile cannot be deleted",
                      client.delete("/api/profiles/" + profile_id).status_code == 400)
                Config.set_model("deepseek-v4-flash")
                check("topbar model switch updates active profile",
                      Config.get_profile(profile_id)["model"] == "deepseek-v4-flash")
                client.post("/api/profiles/deepseek-default/activate")
                check("switching back restores the first key", Config.DEEPSEEK_API_KEY == "first-test-key"
                      and client.delete("/api/profiles/" + profile_id).status_code == 200)
                check("profile storage preserves unrelated env variables",
                      dotenv_values(env_path)["OTHER_KEY"] == "unchanged")

    from types import SimpleNamespace
    from LLMs.ipp_executor import IPPProvider
    with patch.multiple(Config, OPENAI_API_KEY="test-key-1234", LLM_PROVIDER="openai",
                        OPENAI_MODEL="gpt-4o", _active_model=None), patch(
                            "LLMs.deepseek.provider.OpenAI") as sdk:
        sdk.return_value.chat.completions.create.return_value = iter([
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(
                content="ok", tool_calls=None))], usage=None)])
        provider = IPPProvider()
        completion = provider.create_completion([{"role": "user", "content": "test"}])
        call = sdk.return_value.chat.completions.create.call_args.kwargs
        check("OpenAI client uses selected URL and model",
              sdk.call_args.kwargs["base_url"] == Config.OPENAI_BASE_URL
              and call["model"] == "gpt-4o" and
              completion.choices[0].message.content == "ok")
        check("OpenAI request omits DeepSeek thinking fields",
              "extra_body" not in call and call["stream_options"]["include_usage"])


def test_agents_execution():
    print("\n[4d] agents.acp — engine discovery + resolution (no API calls)")
    r = ipp_api.execute("agents.acp", {"operation": "list_engines"})
    check("list_engines", r.ok and len(r.output["engines"]) >= 3,
          str(r.output)[:120])

    r = ipp_api.execute("agents.acp", {"operation": "default_engine"})
    check("default_engine", r.ok and r.output["default_engine"])

    r = ipp_api.execute("agents.acp",
                        {"operation": "resolve",
                         "data": {"engine_id": "copilot"}})
    check("resolve copilot engine", r.ok and r.output["resolved"] is True,
          str(r.output)[:120])


def test_chat_history_execution():
    print("\n[4e] chat_history.persistence — project CRUD")
    r = ipp_api.execute("chat_history.persistence",
                        {"operation": "create_project",
                         "data": {"name": "ipp-test-project",
                                  "description": "IPP v0.2.8 verification"}})
    check("create_project", r.ok and "project" in r.output, str(r.output)[:120])
    pid = r.output["project"].get("id")

    r = ipp_api.execute("chat_history.persistence",
                        {"operation": "list_projects"})
    check("list_projects", r.ok and any(
        p.get("id") == pid for p in r.output["projects"]))

    if pid:
        r = ipp_api.execute("chat_history.persistence",
                            {"operation": "delete_project",
                             "data": {"project_id": pid}})
        check("delete_project", r.ok and r.output["deleted"])


def test_ui_execution():
    print("\n[4f] ui.web — interface operations")
    r = ipp_api.execute("ui.web", {"operation": "version"})
    check("version", r.ok and r.output["ipp_version"] == "0.2.8", str(r.output))

    r = ipp_api.execute("ui.web", {"operation": "server_status"})
    check("server_status", r.ok and "running" in r.output)

    r = ipp_api.execute("ui.web",
                        {"operation": "start_server",
                         "data": {"host": "127.0.0.1", "port": 5050}})
    check("start_server config", r.ok and r.output["url"] == "http://127.0.0.1:5050")

    from unittest.mock import patch
    from types import SimpleNamespace
    from config import Config
    from chat_history.conversations import ConversationStore
    from ui import web_server
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "notes.txt").write_text("before", encoding="utf-8")
        (root / ".env").write_text("test-secret", encoding="utf-8")
        with patch.object(Config, "WORKSPACE_ROOT", root), patch(
                "tools.codex.tools._WORKSPACE", root), patch(
                "chat_history.conversations._STORE", ConversationStore(root / "sessions")):
            client = web_server.app.test_client()
            listed = client.get("/api/files").get_json()
            check("file panel lists structured workspace entries",
                  any(item["path"] == "notes.txt" for item in listed["entries"]) and
                  not any(item["name"] == ".env" for item in listed["entries"]))
            check("file panel reads text through tools.mcp",
                  client.post("/api/file/read", json={"path": "notes.txt"}).get_json()["content"] == "before")
            updated = client.post("/api/file/write", json={"path": "notes.txt", "content": "after"})
            check("file panel saves existing text files", updated.status_code == 200 and
                  (root / "notes.txt").read_text(encoding="utf-8") == "after")
            check("file panel denies hidden credentials and traversal",
                  client.post("/api/file/read", json={"path": ".env"}).status_code == 400 and
                  client.get("/api/files?path=../").status_code == 400)
            check("tools panel runs read-only tool, blocks shell and hidden file",
                  client.post("/api/tools/run", json={"tool_name": "current_time",
                      "arguments": {}}).status_code == 200 and
                  client.post("/api/tools/run", json={"tool_name": "shell_command",
                      "arguments": {"command": "echo no"}}).status_code == 403 and
                  client.post("/api/tools/run", json={"tool_name": "read_file",
                      "arguments": {"path": ".env"}}).status_code == 403)
            created = client.post("/api/history", json={"engine_type": "copilot"})
            session_id = created.get_json()["id"]
            agent = SimpleNamespace(messages=[{"role": "user", "content": "hello"},
                                              {"role": "assistant", "content": "world"}])
            web_server._save_chat(session_id, "copilot", agent, "hello", "world")
            saved = client.get("/api/history/" + session_id).get_json()
            check("history persisted through chat_history.persistence",
                  saved["messages"][-1]["content"] == "world" and
                  "state" not in saved and
                  client.get("/api/history").get_json()["conversations"][0]["id"] == session_id)
            restored = web_server._get_agent(session_id, "copilot")
            check("history restores engine messages", restored.messages == agent.messages)
            check("history deletes saved conversation", client.delete(
                "/api/history/" + session_id).get_json()["deleted"])


def test_harness_execution():
    print("\n[4g] platform.harness — supervisor directive routing")
    r = ipp_api.execute("platform.harness",
                        {"operation": "execute",
                         "data": {"node_id": "knowledge_graph.kgp",
                                  "payload": {"operation": "stats"}}})
    check("harness routes directives", r.ok)


def test_mcp_execution():
    print("\n[4h] mcp.client — server discovery (no live server needed)")
    r = ipp_api.execute("mcp.client", {"operation": "list"})
    check("list discovers servers", r.ok and "servers" in r.output)
    r = ipp_api.execute("mcp.client",
                        {"operation": "register_manual",
                         "data": {"name": "demo-server",
                                   "command": "echo \"{}\""}})
    check("register_manual", r.ok and r.output["registered"] is True)


# ══════════════════════════════════════════════════════════════════════════════
# 5. Guardrail enforcement (§5.6)
# ══════════════════════════════════════════════════════════════════════════════

def test_guardrails():
    print("\n[5] Guardrail envelope enforcement")
    # 5a. Payload schema violation → pre-execution rejection (ι_pre)
    r = ipp_api.execute("tools.mcp", {"no_operation_key": True})
    schema_check = r.policy.checks.get("schema", {})
    check("schema violation rejected", r.record.status == "rejected"
          and r.policy.error_code == "IPP_INTEGRITY_PAYLOAD_INVALID"
          and "operation" in str(schema_check.get("violation", "")),
          f"status={r.record.status} code={r.policy.error_code}")

    # 5b. Unknown operation → handler error → graceful fallback (ε)
    r = ipp_api.execute("knowledge_graph.kgp", {"operation": "no_such_op"})
    check("unknown op → graceful fallback",
          r.record.status == "fallback" and r.record.fallback_used
          and "platform.harness" in r.record.fallback_path,
          r.record.status)

    # 5c. Rate limit enforcement with a purpose-built executor (π)
    defn = load_definition_file(ROOT / "knowledge_graph" / "ipp.json").to_dict()
    defn["node_id"] = "test.rate_limited"
    defn["channels"][0]["ipp_executor"]["policy"]["rate_limit_rps"] = 1
    defn["channels"][0]["ipp_executor"]["policy"]["security_clearance"] = "public"
    ex = ipp_api.get_constructor().construct_from_dict(
        defn, lambda p, c: {"ok": True})
    first = ex.execute({"operation": "stats"})
    second = ex.execute({"operation": "stats"})
    check("rate limit: 1st passes", first.ok)
    check("rate limit: 2nd rejected", not second.ok
          and second.policy.error_code == "IPP_POLICY_RATE_LIMIT",
          second.policy.error_code)

    # 5d. Integrity: checksum mismatch rejection (ι_pre)
    payload = {"operation": "stats"}
    good = compute_checksum(payload)
    bad = compute_checksum({"operation": "tampered"})
    r = ipp_api.execute("knowledge_graph.kgp", payload, expected_checksum=bad)
    check("checksum mismatch rejected", not r.ok
          and r.policy.error_code == "IPP_INTEGRITY_CHECKSUM_MISMATCH",
          r.policy.error_code)
    r = ipp_api.execute("knowledge_graph.kgp", payload, expected_checksum=good)
    check("checksum match accepted", r.ok)

    # 5e. Circuit breaker: failing handler trips the breaker (ε)
    defn2 = load_definition_file(ROOT / "knowledge_graph" / "ipp.json").to_dict()
    defn2["node_id"] = "test.breaker"
    defn2["channels"][0]["ipp_executor"]["policy"]["rate_limit_rps"] = 0
    defn2["channels"][0]["ipp_executor"]["error_handling"]["circuit_breaker"] = {
        "failure_threshold": 1, "recovery_timeout_ms": 60000}
    ex2 = ipp_api.get_constructor().construct_from_dict(
        defn2, lambda p, c: (_ for _ in ()).throw(RuntimeError("boom")))
    r1 = ex2.execute({"operation": "x"})
    r2 = ex2.execute({"operation": "x"})
    check("breaker: 1st fails (fallback path)",
          r1.record.status in ("failed", "rejected", "fallback"),
          r1.record.status)
    check("breaker: 2nd rejected pre-execution",
          r2.policy.error_code == "IPP_ERROR_CIRCUIT_OPEN",
          r2.policy.error_code)

    # 5f. Retry with backoff: transient failure then success (ε)
    defn3 = load_definition_file(ROOT / "knowledge_graph" / "ipp.json").to_dict()
    defn3["node_id"] = "test.retry"
    defn3["channels"][0]["ipp_executor"]["policy"]["rate_limit_rps"] = 0
    defn3["channels"][0]["ipp_executor"]["policy"]["retry_policy"] = {
        "max_retries": 2, "backoff_strategy": "constant"}
    state = {"calls": 0}

    def handler3(p, c):
        state["calls"] += 1
        if state["calls"] < 3:
            raise RuntimeError("transient")
        return {"ok": True}

    ex3 = ipp_api.get_constructor().construct_from_dict(defn3, handler3)
    r3 = ex3.execute({"operation": "x"})
    check("retry: succeeds after 2 retries", r3.ok and state["calls"] == 3,
          f"calls={state['calls']}")

    # 5g. Escalation path (ε → escalate)
    defn4 = load_definition_file(ROOT / "knowledge_graph" / "ipp.json").to_dict()
    defn4["node_id"] = "test.escalate"
    ex4 = ipp_api.get_constructor().construct_from_dict(
        defn4, lambda p, c: {"ok": True})
    rec = ex4.escalate({"operation": "x"}, ExecutionContext(),
                       ipp.datatypes.ExecutionRecord(node_id="test.escalate"),
                       "human review required")
    check("escalation recorded", rec.record.status == "escalated"
          and rec.record.escalated)


# ══════════════════════════════════════════════════════════════════════════════
# 6. Recursive self-improvement — hot swap (I4 / I5, §8.3)
# ══════════════════════════════════════════════════════════════════════════════

def test_entrypoint_enforcement():
    print("\n[5b] IPP enforced at every entry point (CLI, codex boot, web API)")
    from CLI import ipp_command
    check("CLI exposes ipp_command", callable(ipp_command))
    import codex
    check("codex.py boots IPP platform", callable(getattr(codex, "_boot_ipp", None)))
    boot = codex._boot_ipp()
    check("boot registers nodes", boot["total"] >= 18
          and boot["registered"] >= 0, str(boot))
    check("boot audit chain verified", boot["audit"] is True)
    from ui.web_server import app
    rules = {r.rule for r in app.url_map.iter_rules()}
    check("web /api/ipp route", "/api/ipp" in rules)
    check("web /api/ipp/nodes route", "/api/ipp/nodes" in rules)
    check("web /api/ipp/audit route", "/api/ipp/audit" in rules)


def test_hot_swap():
    print("\n[6] Constructor re-invocation — atomic hot swap (I4/I5)")
    reg = ipp_api.get_registry()
    node_id = "knowledge_graph.kgp"
    before = reg.get_node_info(node_id)["runtime"]["generation"]
    old_executor = reg.get_executor(node_id)

    # Supervisor modifies ξ_decl and re-invokes Γ (recall, §8.3)
    new_defn = load_definition_file(ROOT / "knowledge_graph" / "ipp.json").to_dict()
    new_defn["channels"][0]["ipp_object"]["process"]["description"] += \
        " [improved by supervisor: tightened latency budget]"
    new_defn["channels"][0]["ipp_executor"]["policy"]["max_latency_ms"] = 500

    ipp_api.hot_swap(node_id, new_defn)
    after = reg.get_node_info(node_id)["runtime"]["generation"]
    new_executor = reg.get_executor(node_id)

    check("generation incremented", after == before + 1, f"{before} → {after}")
    check("executor replaced", new_executor is not old_executor)
    check("improved policy active", new_executor.max_latency_ms == 500)

    r = ipp_api.execute(node_id, {"operation": "stats"})
    check("hot-swapped executor executes", r.ok)


# ══════════════════════════════════════════════════════════════════════════════
# 6b. Channel operations — add / remove / internal re-spec (§6.3, §8.3)
# ══════════════════════════════════════════════════════════════════════════════

def test_recall_channel_integrity():
    print("\n[6a] Channel-scoped recall — table + internal wiring intact (§8.3)")
    state = {"b_calls": 0}

    def handler_a(p, c):
        return {"value": p.get("value", 0) + 1}

    def handler_b(p, c):
        state["b_calls"] += 1
        return {"value": p.get("value", 0) + 10}

    defn = {
        "$schema": IPP_028_SCHEMA, "ipp_version": "0.2.8",
        "node_id": "test.recall",
        "channels": [channel_dict("test.recall", "ch_a"),
                     channel_dict("test.recall", "ch_b")],
        "internal_topology": {"edges": [
            {"from": {"channel_id": "ch_a", "port": "output"},
             "to": {"channel_id": "ch_b", "port": "input"},
             "mode": "blocking", "timeout_ms": 30000}]},
    }
    constructor = ipp_api.get_constructor()
    peers, _ = constructor.construct_all(
        IPPDefinition.from_dict(copy_deep(defn)),
        handlers={"ch_a": handler_a, "ch_b": handler_b})
    obj_b, ex_b = peers["ch_b"]
    peers = dict(peers)  # live sibling map

    # ── recall ch_a (NON-default channel) ──────────────────────────────
    new_defn = IPPDefinition.from_dict(copy_deep(defn))
    new_defn.channel("ch_a").ipp_executor.policy.max_latency_ms = 999
    obj_a = peers["ch_a"][0]
    new_obj_a, new_ex_a = obj_a.recall(new_defn.to_dict(), channels=peers)
    check("recall returns the recalled channel's pair (not the first)",
          new_obj_a.channel_id == "ch_a" and new_ex_a.channel_id == "ch_a",
          f"obj={new_obj_a.channel_id} ex={new_ex_a.channel_id}")
    check("recalled executor carries the modified declaration",
          new_ex_a.max_latency_ms == 999, str(new_ex_a.max_latency_ms))
    check("recalled executor wired into node routing table (Step 6)",
          new_ex_a.channel_executor("ch_b") is ex_b)
    check("sibling executor untouched (I14)",
          peers["ch_b"][1] is ex_b and ex_b.channel_executor("ch_a")
          is new_ex_a)
    check("I^out re-wired onto the new channel (internal edge kept)",
          len(new_ex_a.realized_topology.internal_out) == 1
          and new_ex_a.realized_topology.internal_out[0]
          ["to"]["channel_id"] == "ch_b")
    check("I^in of sibling points at the new channel",
          len(ex_b.realized_topology.internal_in) == 1
          and ex_b.realized_topology.internal_in[0]
          ["from"]["channel_id"] == "ch_a")

    # the re-wired pipeline still dispatches end-to-end (X8)
    r = new_ex_a.execute({"value": 0})
    check("re-wired internal dispatch works after recall",
          r.ok and r.routing.internal_targets
          and r.routing.internal_targets[0]["status"] == "completed",
          str(r.routing.internal_targets))
    check("target handler executed once",
          state["b_calls"] == 1, f"b_calls={state['b_calls']}")

    # ── executor-initiated recall with rewire=True (I11, non-default ch)
    old_ex_b = ex_b
    new_obj_b, new_ex_b = old_ex_b.recall(
        new_defn.to_dict(), channels=peers)
    check("executor recall (γ_Ξ) re-constructs its channel",
          new_ex_b.channel_id == "ch_b" and new_ex_b is not old_ex_b)


# ══════════════════════════════════════════════════════════════════════════════
# 6b. Channel operations — add / remove / internal re-spec (§6.3, §8.3)
# ══════════════════════════════════════════════════════════════════════════════

def test_channel_ops():
    print("\n[6b] Channel hot-add / removal / internal re-spec (§6.3, §8.3)")
    node_id = "chat_history.persistence"
    reg = ipp_api.get_registry()
    # ── add_channel: hot-add a new channel to a live node ───────────────
    sibling_before = reg.get_channel_executor(node_id, "default")
    added = ipp_api.add_channel(
        node_id, channel_dict(node_id, "ingest"),
        internal_topology={"edges": [
            {"from": {"channel_id": "default", "port": "output"},
             "to": {"channel_id": "ingest", "port": "input"},
             "mode": "non_blocking"}]})
    check("add_channel constructs (Ω_{n+1}, Ξ_{n+1})",
          added["channel_id"] == "ingest"
          and "ingest" in reg.list_channels(node_id))
    check("add_channel wires internal edge (I^out on default)",
          any(e.get("to", {}).get("channel_id") == "ingest"
              for e in reg.get_channel_executor(node_id, "default")
              .realized_topology.internal_out))
    check("add_channel never rebuilds siblings (I14)",
          reg.get_channel_executor(node_id, "default") is sibling_before)

    # the new channel executes independently (I12–I14)
    r = ipp_api.execute_channel(node_id, "ingest", {"operation": "hello"})
    check("new channel executes through its own envelope",
          r.record.channel_id == "ingest", r.record.channel_id)

    # ── remove_channel: drain + destroy; incident edges dropped ─────────
    removed = ipp_api.remove_channel(node_id, "ingest")
    check("remove_channel drains and destroys channel k",
          removed["removed"] is True
          and "ingest" not in ipp_api.get_registry().list_channels(node_id))
    check("incident internal edges dropped (I15 re-wire)",
          removed["internal_edges"] == 0
          and ipp_api.get_registry()
          .get_channel_executor(node_id, "default")
          .realized_topology.internal_out == [])

    # ── recall_internal: atomic internal re-spec ────────────────────────
    # R2 — self-edge must be rejected atomically
    self_edge = {"edges": [
        {"from": {"channel_id": "default", "port": "output"},
         "to": {"channel_id": "default", "port": "input"},
         "mode": "blocking", "timeout_ms": 1000}]}
    try:
        ipp_api.recall_internal(node_id, self_edge)
        rejected = False
    except (ValueError, KeyError):
        rejected = True
    check("recall_internal rejects invalid topology (R2)",
          rejected, "self-edge accepted?!")
    check("rejected re-spec left topology untouched (atomic)",
          ipp_api.get_registry()
          .get_channel_executor(node_id, "default")
          .realized_topology.internal_out == [])

    empty_topo = {"edges": []}
    res = ipp_api.recall_internal(node_id, empty_topo)
    check("recall_internal atomically re-wires E_int (empty set)",
          res["internal_edges"] == []
          and ipp_api.get_registry()
          .get_channel_executor(node_id, "default")
          .realized_topology.internal_out == [])


# ══════════════════════════════════════════════════════════════════════════════
# 7. Provenance / audit completeness (I6 / X3 / X9)
# ══════════════════════════════════════════════════════════════════════════════

def test_audit():
    print("\n[7] Provenance & audit chain (spec §5, invariants I6/X3/X9)")
    ok, detail = ipp_api.audit_verify()
    check("audit hash chain verifies (all channels)", ok, detail)
    records = ipp_api.audit_read(limit=20, node_id="knowledge_graph.kgp")
    check("audit records for kgp exist", len(records) >= 1)
    # Every record must carry the chain hash; execution/resolution
    # records must carry both checksums (rejection records legitimately
    # have no output — pre-execution rejections).
    all_chained = all(bool(r.get("record_hash")) for r in records)
    check("all records chained (record_hash present)", all_chained)
    full = [r for r in records
            if r.get("status") in ("success", "resolution", "fallback")]
    if full:
        rec = full[0]
        check("execution record has checksums + hashes",
              bool(rec["input_hash"]) and bool(rec["output_checksum"])
              and bool(rec["record_hash"]))
        check("record chained (previous hash present)",
              bool(rec.get("previous_record_hash")) or len(records) == 1)


# ══════════════════════════════════════════════════════════════════════════════
# 8. Migration — μ : F_2.2 → F_2.8, μ : F_2.3 → F_2.8, μ : F_2.6 → F_2.8 (§9)
# ══════════════════════════════════════════════════════════════════════════════

def test_migration():
    print("\n[8] Migration μ : F_2.2 → F_2.8 (spec §9)")
    legacy = {
        "$schema": "https://ipp-spec.org/v0.2.2/schema.json",
        "ipp_version": "0.2.2",
        "node_id": "legacy.node",
        "ipp_object": {
            "input": {"core_flow": {"payload": {"type": "object"},
                                    "metadata": {}, "control_status": {}},
                      "accommodation": {"routing_addressing": {},
                                        "policies_qos": {}},
                      "template": {"schema": {}}},
            "process": {"type": "test", "description": "legacy"},
            "output": {"core_flow": {"payload": {"type": "object"},
                                     "metadata": {}, "control_status": {}},
                       "accommodation": {"routing_addressing": {},
                                         "policies_qos": {}},
                       "template": {"schema": {}}},
        },
        "constructor_declaration": {
            "integrity": {"checksum_algorithm": "sha256",
                          "signature_required": False,
                          "verification_endpoint": None,
                          "payload_validation_schema": None},
            "policy": {"max_cost_per_call_usd": 0.0, "max_latency_ms": 1000,
                       "rate_limit_rps": 0, "security_clearance": "internal",
                       "retry_policy": {"max_retries": 0,
                                        "backoff_strategy": "constant"}},
            "provenance": {"audit_level": "none", "log_endpoint": "",
                           "chain_of_custody": False},
            "error_handling": {"fallback_nodes": [],
                               "circuit_breaker": {"failure_threshold": 5,
                                                   "recovery_timeout_ms": 30000},
                               "escalation_policy": {"max_escalation_depth": 1,
                                                     "escalation_delay_ms": 0}},
        },
    }
    migrated = migrate_v022(legacy)
    check("constructor_declaration ↦ ipp_executor",
          "ipp_executor" in migrated["channels"][0]
          and "constructor_declaration" not in migrated)
    check("single pair wrapped into channels (channel_id default, §2.1)",
          migrated["channels"][0]["channel_id"] == "default"
          and "ipp_object" in migrated["channels"][0])
    check("schema/version bumped",
          migrated["$schema"] == IPP_028_SCHEMA
          and migrated["ipp_version"] == "0.2.8")
    check("vacuous edge_capabilities added (I9)",
          "edge_capabilities" in migrated["channels"][0]["ipp_executor"]
          and "upstream_compatible"
          in migrated["channels"][0]["ipp_executor"]["edge_capabilities"])
    check("migrated definition validates",
          validate_definition(migrated) == [])


def test_migration_v023():
    print("\n[8b] Migration μ : F_2.3 → F_2.8 — topology decoupling (I9)")
    v023 = {
        "$schema": "https://ipp-spec.org/v0.2.3/schema.json",
        "ipp_version": "0.2.3",
        "node_id": "legacy.node",
        "ipp_object": {
            "input": {"core_flow": {"payload": {"type": "object"},
                                    "metadata": {}, "control_status": {}},
                      "accommodation": {"routing_addressing": {},
                                        "policies_qos": {}},
                      "template": {"schema": {}}},
            "process": {"type": "test", "description": "legacy"},
            "output": {"core_flow": {"payload": {"type": "object"},
                                     "metadata": {}, "control_status": {}},
                       "accommodation": {"routing_addressing": {},
                                         "policies_qos": {}},
                       "template": {"schema": {}}},
        },
        "ipp_executor": {
            "integrity": {"checksum_algorithm": "sha256",
                          "signature_required": False,
                          "verification_endpoint": None,
                          "payload_validation_schema": None},
            "policy": {"max_cost_per_call_usd": 0.0, "max_latency_ms": 1000,
                       "rate_limit_rps": 0, "security_clearance": "internal",
                       "retry_policy": {"max_retries": 0,
                                        "backoff_strategy": "constant"}},
            "provenance": {"audit_level": "none", "log_endpoint": "",
                           "chain_of_custody": False},
            "error_handling": {"fallback_nodes": [],
                               "circuit_breaker": {"failure_threshold": 5,
                                                   "recovery_timeout_ms": 30000},
                               "escalation_policy": {"max_escalation_depth": 1,
                                                     "escalation_delay_ms": 0}},
            "edge_topology": {
                "upstream": ["agents.acp"],
                "downstream": ["tools.mcp", "llms.api"],
                "routing_rules": {"dispatch": "multicast"},
                "edge_constraints": {"max_parallel_edges": 2,
                                     "require_acknowledgment": False,
                                     "backpressure_policy": "buffer"},
            },
        },
    }
    migrated, realized = migrate_v023(v023)
    check("edge_topology removed from F (I9)",
          "edge_topology" not in migrated["channels"][0]["ipp_executor"]
          and "upstream" not in migrated["channels"][0]
          ["ipp_executor"]["edge_capabilities"])
    check("single pair wrapped into channels (channel_id default)",
          migrated["channels"][0]["channel_id"] == "default")
    check("capability space derived from peers",
          any(c["node_class"] == "agents"
              for c in migrated["channels"][0]
              ["ipp_executor"]["edge_capabilities"]["upstream_compatible"])
          and any(c["node_class"] == "tools"
                  for c in migrated["channels"][0]
                  ["ipp_executor"]["edge_capabilities"]["downstream_compatible"]))
    check("version bumped to 0.2.8",
          migrated["ipp_version"] == "0.2.8")
    check("concrete wiring preserved as τ* (runtime state)",
          realized["downstream"] == ["tools.mcp", "llms.api"]
          and realized["upstream"] == ["agents.acp"]
          and realized["routing_rules"]["dispatch"] == "multicast")
    check("migrated definition validates", validate_definition(migrated) == [])


def test_migration_v026():
    print("\n[8c] Migration μ : F_2.6 → F_2.8 — channels restructure (§2.1)")
    v026 = {
        "$schema": "https://ipp-spec.org/v0.2.6/schema.json",
        "ipp_version": "0.2.6",
        "node_id": "legacy.node",
        "ipp_object": {
            "input": {"core_flow": {"payload": {"type": "object"},
                                    "metadata": {}, "control_status": {}},
                      "accommodation": {"routing_addressing": {},
                                        "policies_qos": {}},
                      "template": {"schema": {}}},
            "process": {"type": "test", "description": "legacy"},
            "output": {"core_flow": {"payload": {"type": "object"},
                                     "metadata": {}, "control_status": {}},
                       "accommodation": {"routing_addressing": {},
                                         "policies_qos": {}},
                       "template": {"schema": {}}},
        },
        "ipp_executor": {
            "integrity": {"checksum_algorithm": "sha256",
                          "signature_required": False,
                          "verification_endpoint": None,
                          "payload_validation_schema": None},
            "policy": {"max_cost_per_call_usd": 0.0, "max_latency_ms": 1000,
                       "rate_limit_rps": 0, "security_clearance": "internal",
                       "retry_policy": {"max_retries": 0,
                                        "backoff_strategy": "constant"}},
            "provenance": {"audit_level": "none", "log_endpoint": "",
                           "chain_of_custody": False},
            "error_handling": {"fallback_nodes": [],
                               "circuit_breaker": {"failure_threshold": 5,
                                                   "recovery_timeout_ms": 30000},
                               "escalation_policy": {"max_escalation_depth": 1,
                                                     "escalation_delay_ms": 0}},
            "edge_capabilities": {
                "upstream_compatible": [],
                "downstream_compatible": [],
                "routing_modes": ["unicast"],
                "constraint_envelope": {
                    "max_parallel_edges": 8, "acknowledgment": "optional",
                    "backpressure_modes": ["buffer"],
                    "resolution_policy": "constructor_resolved"},
            },
        },
    }
    migrated = migrate_v026(v026)
    check("single pair wrapped into channels[0] (channel_id default)",
          migrated["channels"][0]["channel_id"] == "default"
          and "ipp_object" in migrated["channels"][0]
          and "ipp_executor" in migrated["channels"][0])
    check("top-level pair removed",
          "ipp_object" not in migrated and "ipp_executor" not in migrated)
    check("schema/version bumped to 0.2.8",
          migrated["$schema"] == IPP_028_SCHEMA
          and migrated["ipp_version"] == "0.2.8")
    check("capability space preserved",
          migrated["channels"][0]["ipp_executor"]["edge_capabilities"]
          ["constraint_envelope"]["max_parallel_edges"] == 8)
    check("migrated definition validates", validate_definition(migrated) == [])


# ══════════════════════════════════════════════════════════════════════════════
# 9. Graph context 𝒢 + topology resolution (I10) + re-wiring (I11)
# ══════════════════════════════════════════════════════════════════════════════

def test_graph_context_and_rewire():
    print("\n[9] Graph context 𝒢, topology resolution (I10) & re-wiring (I11)")
    g = ipp_api.graph_context()
    check("𝒢 exposes registry 𝒩", "registry" in g and len(g["registry"]) >= 19)
    check("𝒢 exposes candidate edges ℰ_cand",
          "candidates" in g and len(g["candidates"]) >= 1)
    check("𝒢 exposes supervisor intent 𝒫_sup",
          "intent" in g and isinstance(g["intent"], dict))
    check("𝒢 registry carries per-channel capability spaces (v0.2.8)",
          all("capabilities" in v and "channels" in v
              for v in g["registry"].values()))

    # Every channel's τ* conforms to its K_τ (Theorem 7)
    ok_all = True
    for nid in ipp_api.list_nodes():
        info = ipp_api.get_node_info(nid)
        for cid in info.get("channels") or []:
            chan_decl = next(
                (c for c in info["definition"]["channels"]
                 if c["channel_id"] == cid), None)
            if chan_decl is None:
                ok_all = False
                continue
            ks = chan_decl.get("ipp_executor", {}) \
                .get("edge_capabilities", {})
            max_p = (ks.get("constraint_envelope") or {}).get(
                "max_parallel_edges", 1)
            rt = ipp_api.get_registry().get_channel_executor(nid, cid) \
                .realized_topology
            if rt is None or len(rt.downstream) > max_p:
                ok_all = False
    check("all τ* conform to K_τ (X5/Theorem 7)", ok_all)

    # Re-wiring (I11) — γ_Ξ ↝ Γ with a modified graph context; the file
    # is never touched.
    target = "chat_history.persistence"
    file_before = json.loads((ROOT / "chat_history" / "ipp.json")
                             .read_text(encoding="utf-8"))
    new_g = {
        "registry": {"platform.harness": {"node_class": "platform"},
                     "ui.web": {"node_class": "ui"}},
        "candidates": [{"source": "ui.web", "target": target}],
        "intent": {"prefer_upstream": [], "prefer_downstream": [],
                   "preferred_routing": "unicast"},
    }
    result = ipp_api.rewire(target, "", new_g)
    check("rewire re-resolves τ* against 𝒢' (I11)",
          "downstream" in result and result["node_id"] == target
          and result["channel_id"] == "default",
          str(result))
    file_after = json.loads((ROOT / "chat_history" / "ipp.json")
                            .read_text(encoding="utf-8"))
    check("Json File never edited by re-wiring",
          file_before == file_after)

    # Resolution events are audited (Λ8)
    records = ipp_api.audit_read(limit=20, node_id=target)
    check("resolution events recorded in provenance (Λ8)",
          any(r.get("operation") in ("resolve", "rewire")
              for r in records))

    # Restore the deployment wiring
    ipp_api.auto_register(ROOT)


# ══════════════════════════════════════════════════════════════════════════════
# 9b. Harness supervision channel — declared internal edge (X8/X9)
# ══════════════════════════════════════════════════════════════════════════════

def test_harness_supervision():
    print("\n[9b] platform.harness supervision channel (internal edge)")
    reg = ipp_api.get_registry()
    check("supervision channel constructed (|I| = 2n + 1)",
          reg.has_node("platform.harness")
          and "supervision" in reg.list_channels("platform.harness"))
    sup_ex = reg.get_channel_executor("platform.harness", "supervision")
    check("I^in of supervision wired (Step 6)",
          len(sup_ex.realized_topology.internal_in) == 1
          and sup_ex.realized_topology.internal_in[0]
          ["from"]["channel_id"] == "default")

    before = sup_ex.object.sigma["counters"]["invocations"]
    r = ipp_api.execute("platform.harness", {"operation": "list_nodes"})
    check("harness directive executes", r.ok)
    check("internal edge dispatched (non_blocking, X8)",
          len(r.routing.internal_targets) == 1
          and r.routing.internal_targets[0]["to_channel_id"] == "supervision"
          and r.routing.internal_targets[0]["mode"] == "non_blocking",
          str(r.routing.internal_targets))
    time.sleep(0.5)  # let the fire-and-forget thread land
    after = sup_ex.object.sigma["counters"]["invocations"]
    check("supervision channel processed the internal copy",
          after == before + 1, f"{before} → {after}")
    check("supervision state carries latest summary (Axiom O3)",
          "latest_supervision" in
          sup_ex.object.sigma.get("session_data", {}))
    check("cross-channel state isolation (Axiom O5)",
          "latest_supervision" not in
          reg.get_executor("platform.harness").object.sigma
          .get("session_data", {}))

    # X9 — traversals recorded in BOTH logs
    sup_recs = sup_ex.audit_log.read(50)
    check("X9: target log records internal delivery",
          any(r.get("internal_edges") for r in sup_recs))
    def_recs = reg.get_executor("platform.harness").audit_log.read(50)
    check("X9: source log records internal_dispatch traversal",
          any(r.get("operation") == "internal_dispatch"
              for r in def_recs))
    ok, detail = sup_ex.audit_log.verify()
    check("supervision audit chain verifies (X3)", ok, detail)


# ══════════════════════════════════════════════════════════════════════════════

def copy_deep(value):
    import copy
    return copy.deepcopy(value)


def main():
    print("=" * 70)
    print(f"IPP v0.2.8 Platform Verification — {ipp.__version__}")
    print("=" * 70)
    test_json_validation()
    test_internal_topology_rules()
    test_json_strict_completeness()
    test_registration()
    test_construction()
    test_folder_executor_surfaces()
    test_folder_ipp_objects()
    test_independence()
    test_subnode_execution()
    test_routing_topology()
    test_multi_channel_pipeline()
    test_internal_flow_control()
    test_knowledge_graph_execution()
    test_tools_execution()
    test_llms_execution()
    test_agents_execution()
    test_chat_history_execution()
    test_ui_execution()
    test_harness_execution()
    test_mcp_execution()
    test_guardrails()
    test_entrypoint_enforcement()
    test_hot_swap()
    test_recall_channel_integrity()
    test_channel_ops()
    test_audit()
    test_migration()
    test_migration_v023()
    test_migration_v026()
    test_graph_context_and_rewire()
    test_harness_supervision()
    print("\n" + "=" * 70)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    print("=" * 70)
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
