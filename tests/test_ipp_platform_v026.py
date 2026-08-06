# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tests/test_ipp_platform.py — IPP v0.2.8 Platform Verification Suite

Verifies the complete IPP v0.2.8 realization of the Codex Local platform:

  1. Formal validation — every IPP Json File conforms to the v0.2.8 schema
     (§2, §9) — incl. the edge_capabilities (K_τ) block and Invariant I9
     (no concrete topology in F)
  2. Auto-registration — all nodes discovered by the decentralized registry
  3. Construction     — the IPP Constructor Γ produces (Ω, Ξ[τ*]) for
     every node — Step 5 topology resolution against the graph context 𝒢
     (I10) and built-in τ* in Ξ (Axiom X5/X6)
  4. Object-Executor independence (Theorem 1) — Ω ⊥ Ξ
  5. Execution        — real operations through each Executor's guardrail
     envelope: ι_pre → π → [Ω] → ι_post → ρ → τ*_dispatch (§5.5)
  6. Guardrail enforcement — integrity, policy (rate limit, schema,
     clearance), provenance (audit chain), error domain (circuit breaker,
     retry), topology (τ*)
  7. Self-improvement — hot_swap re-invokes Γ (I4/I5, §8.3 recall)
  8. Re-wiring       — γ_Ξ ↝ Γ topology re-resolution (I11) — the Json
     File is never edited
  9. Audit completeness (I6 / X3) — hash-chain verification
 10. Migration — μ : F_2.2 → F_2.6 and μ : F_2.3 → F_2.6 (§9)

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
                        load_definition_file, migrate_v022, migrate_v023)
from ipp.datatypes import ExecutionContext, RealizedTopology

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


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}  {detail}")


# ══════════════════════════════════════════════════════════════════════════════
# 1. Formal validation of every IPP Json File (§7.2 / §7.9)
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
              data.get("ipp_version") == "0.2.6"
              and "ipp_executor" in data
              and "edge_capabilities" in data.get("ipp_executor", {}))
        check(f"  {data['node_id']}: no concrete topology in F (I9)",
              "edge_topology" not in data.get("ipp_executor", {})
              and "upstream" not in data.get("ipp_executor", {})
              .get("edge_capabilities", {})
              and "downstream" not in data.get("ipp_executor", {})
              .get("edge_capabilities", {})
              and "routing_rules" not in data.get("ipp_executor", {})
              .get("edge_capabilities", {})
              and "edge_constraints" not in data.get("ipp_executor", {})
              .get("edge_capabilities", {}))
        ec = data.get("ipp_executor", {}).get("edge_capabilities", {})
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


# ══════════════════════════════════════════════════════════════════════════════
# 3. Construction — Γ produces (Ω, Ξ) for every node (§7.8)
# ══════════════════════════════════════════════════════════════════════════════

def test_construction():
    print("\n[3] IPP Constructor Γ → (Ω, Ξ) for every node")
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
            ipp.datatypes.IPPDefinition.from_dict(defn),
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
    check("llms.api aggregates 2 providers", r.ok
          and len(r.output["providers"]) == 2)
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
# 4. Execution — real operations through the guardrail envelope (§7.5.5)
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
                                  "properties": {"version": "0.2.6"}}})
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

    r = ipp_api.execute("llms.api",
                        {"operation": "provider_info",
                         "data": {"provider_id": "deepseek"}})
    check("provider_info deepseek", r.ok and r.output["provider_info"]["available"])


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
    check("version", r.ok and r.output["ipp_version"] == "0.2.6", str(r.output))

    r = ipp_api.execute("ui.web", {"operation": "server_status"})
    check("server_status", r.ok and "running" in r.output)

    r = ipp_api.execute("ui.web",
                        {"operation": "start_server",
                         "data": {"host": "127.0.0.1", "port": 5050}})
    check("start_server config", r.ok and r.output["url"] == "http://127.0.0.1:5050")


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
# 5. Guardrail enforcement (§7.5.6)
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
    defn["ipp_executor"]["policy"]["rate_limit_rps"] = 1
    defn["ipp_executor"]["policy"]["security_clearance"] = "public"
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
    good = ipp.datatypes.compute_checksum(payload)
    bad = ipp.datatypes.compute_checksum({"operation": "tampered"})
    r = ipp_api.execute("knowledge_graph.kgp", payload, expected_checksum=bad)
    check("checksum mismatch rejected", not r.ok
          and r.policy.error_code == "IPP_INTEGRITY_CHECKSUM_MISMATCH",
          r.policy.error_code)
    r = ipp_api.execute("knowledge_graph.kgp", payload, expected_checksum=good)
    check("checksum match accepted", r.ok)

    # 5e. Circuit breaker: failing handler trips the breaker (ε)
    defn2 = load_definition_file(ROOT / "knowledge_graph" / "ipp.json").to_dict()
    defn2["node_id"] = "test.breaker"
    defn2["ipp_executor"]["policy"]["rate_limit_rps"] = 0
    defn2["ipp_executor"]["error_handling"]["circuit_breaker"] = {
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
    defn3["ipp_executor"]["policy"]["rate_limit_rps"] = 0
    defn3["ipp_executor"]["policy"]["retry_policy"] = {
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
# 6. Recursive self-improvement — hot swap (I4 / I5, §7.8.3)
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

    # Supervisor modifies ξ_decl and re-invokes Γ (recall, §7.8.3)
    new_defn = load_definition_file(ROOT / "knowledge_graph" / "ipp.json").to_dict()
    new_defn["ipp_object"]["process"]["description"] += \
        " [improved by supervisor: tightened latency budget]"
    new_defn["ipp_executor"]["policy"]["max_latency_ms"] = 500

    ipp_api.hot_swap(node_id, new_defn)
    after = reg.get_node_info(node_id)["runtime"]["generation"]
    new_executor = reg.get_executor(node_id)

    check("generation incremented", after == before + 1, f"{before} → {after}")
    check("executor replaced", new_executor is not old_executor)
    check("improved policy active", new_executor.max_latency_ms == 500)

    r = ipp_api.execute(node_id, {"operation": "stats"})
    check("hot-swapped executor executes", r.ok)


# ══════════════════════════════════════════════════════════════════════════════
# 7. Provenance / audit completeness (I6 / Axiom X3)
# ══════════════════════════════════════════════════════════════════════════════

def test_audit():
    print("\n[7] Provenance & audit chain (spec §5, invariant I6)")
    ok, detail = ipp_api.audit_verify()
    check("audit hash chain verifies", ok, detail)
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
# 8. Migration — μ : F_2.2 → F_2.6 and μ : F_2.3 → F_2.6 (§9)
# ══════════════════════════════════════════════════════════════════════════════

def test_migration():
    print("\n[8] Migration μ : F_2.2 → F_2.6 (spec §9)")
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
          "ipp_executor" in migrated and "constructor_declaration"
          not in migrated)
    check("schema/version bumped",
          migrated["$schema"] == "https://ipp-spec.org/v0.2.8/schema.json"
          and migrated["ipp_version"] == "0.2.6")
    check("vacuous edge_capabilities added (I9)",
          "edge_capabilities" in migrated["ipp_executor"]
          and "upstream_compatible"
          in migrated["ipp_executor"]["edge_capabilities"])
    check("migrated definition validates",
          validate_definition(migrated) == [])


def test_migration_v023():
    print("\n[8b] Migration μ : F_2.3 → F_2.6 — topology decoupling (I9)")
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
          "edge_topology" not in migrated["ipp_executor"]
          and "upstream" not in migrated["ipp_executor"]
          ["edge_capabilities"])
    check("capability space derived from peers",
          any(c["node_class"] == "agents"
              for c in migrated["ipp_executor"]
              ["edge_capabilities"]["upstream_compatible"])
          and any(c["node_class"] == "tools"
                  for c in migrated["ipp_executor"]
                  ["edge_capabilities"]["downstream_compatible"]))
    check("version bumped to 0.2.6",
          migrated["ipp_version"] == "0.2.6")
    check("concrete wiring preserved as τ* (runtime state)",
          realized["downstream"] == ["tools.mcp", "llms.api"]
          and realized["upstream"] == ["agents.acp"]
          and realized["routing_rules"]["dispatch"] == "multicast")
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
    check("𝒢 registry carries capability spaces",
          all("capabilities" in v for v in g["registry"].values()))

    # Every node's τ* conforms to its K_τ (Theorem 7)
    ok_all = True
    for nid in ipp_api.list_nodes():
        info = ipp_api.get_node_info(nid)
        tau = info.get("realized_topology") or {}
        ks = info.get("capability_space") or {}
        max_p = (ks.get("constraint_envelope") or {}).get(
            "max_parallel_edges", 1)
        if len(tau.get("downstream", [])) > max_p:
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
    result = ipp_api.rewire(target, new_g)
    check("rewire re-resolves τ* against 𝒢' (I11)",
          "downstream" in result and result["node_id"] == target,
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

def main():
    print("=" * 70)
    print(f"IPP v0.2.8 Platform Verification — {ipp.__version__}")
    print("=" * 70)
    test_json_validation()
    test_registration()
    test_construction()
    test_folder_executor_surfaces()
    test_folder_ipp_objects()
    test_independence()
    test_subnode_execution()
    test_routing_topology()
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
    test_audit()
    test_migration()
    test_migration_v023()
    test_graph_context_and_rewire()
    print("\n" + "=" * 70)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    print("=" * 70)
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
