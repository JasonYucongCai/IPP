# PROJECT CLAUDE.md

# IPP / Codex Local Project Notes

## Project
Multi-engine AI coding agent (Copilot, Codex, Grok, Claude) powered by DeepSeek V4, built on the Information Processing Protocol (IPP) v0.2.8 architecture.

## Key paths
- Root: D:\Deepin\Programming\20260712 Information Process Protocol
- IPP core: `ipp/` (api.py, executor.py, registry.py, constructor.py, schema.py, datatypes.py, object.py, audit.py)
- Tests: `tests/test_ipp_platform.py` (run: `python tests/test_ipp_platform.py` — 464 checks), `tests/live_run.py`
- CLI: `CLI/cli.py`
- Audit logs: `.ipp_audit/` (per-node JSONL, incl. `platform.harness.supervision.jsonl`)
- Config: `ipp.json` (platform.harness — 2 channels + internal edge), `config.py`
- Spec: `IPP_v0.2.8_Specification.md`
- Migration: `migrate_v026_to_v028.py` (v0.2.6 → v0.2.8); old JSONs backed up as `*.v026.bak`

## v0.2.8 architecture (major restructure from v0.2.6)
- **Multi-channel**: every ipp.json declares `channels: [{channel_id, ipp_object, ipp_executor}]` (n ≥ 1). Runtime peers |I| = 2n + 1 (Γ + n objects + n executors), pairwise independent (I12–I14)
- **Internal topology**: optional `internal_topology.edges` (from output port → to input port, distinct channels, mode blocking/non_blocking/callback, timeout_ms for blocking). Port-level DAG (I15), rules R1–R4 validated in schema + constructor
- **Constructor 7-step protocol**: Steps 1–2 construct all Ω_k; 3–4 configure all Ξ_k guards; 5 resolve external τ*_k per channel; 6 validate DAG + wire I^out/I^in into each Ξ_k (Step 6); 7 return
- **Executor**: per-channel Ξ_k with `channel_id`; `RealizedTopology` extended with internal_out/internal_in; `_dispatch_internal` implements X8 (blocking → thread + θ timeout → error `IPP_INTERNAL_TIMEOUT` + separate audited error record; non_blocking → fire & go; callback → result routed back to source input via `from_callback` context). Output `internal_route: []` terminates pipelines. X9: traversals recorded in BOTH source/target audit logs
- **Recall modes** (§8.3): per-channel recall, rewire (external), `recall_internal` (atomic internal re-spec), `add_channel`/`remove_channel` (registry), coordinated hot_swap (whole node, preserves per-channel handlers/classes)
- **platform.harness** is the demo multi-channel node: channels `default` + `supervision`, internal edge default→supervision (non_blocking). Supervision handler `_supervision_handler` in ipp/api.py (state via Axiom O3 `_state` patch)
- `get_constructor().construct()` returns FIRST channel's (obj, ex); `construct_all()` returns `{channel_id: (obj, ex)}`; folder modules pass `channel_id` through their object classes

## Nodes (19; 20 channels)
agents.acp, agents.copilot, agents.codex, agents.grok, agents.claude, llms.api, llms.deepseek, llms.grok, tools.mcp, tools.copilot, tools.codex, tools.grok, tools.claude, mcp.client, knowledge_graph.kgp, chat_history.persistence, ui.web, reference.rp, platform.harness (2 channels)

## Environment
- Windows (nt), use `dir`/`type`/`powershell` not `ls`/`cat`
- Python 3.11+ (verified working on 3.13.9, anaconda3 env `agenti_ai`)
- Run tests from project root with `python tests/test_ipp_platform.py` (pytest NOT installed in agenti_ai env)

## Known observations
- Audit log shows escalated error records (`no_such_op` → `IPP_ERROR_ESCALATED`) — test artifacts from error-domain testing
- README has encoding issues (mojibake) when read via PowerShell — UTF-8 content read with wrong codepage
- Internal blocking edge timeout keeps the primary execution record as success; the timeout surfaces via `routing.internal_targets` status "timeout", a `GuardReport` (internal_dispatch/fallback, `IPP_INTERNAL_TIMEOUT`), and a separate chained error record — do NOT mutate the sealed primary record after audit
- `_wire_internal` ALWAYS resets I^out/I^in (no early return on empty topology) — required for remove_channel/recall_internal correctness
- Callback delivery context strips `internal_callback` to avoid re-triggering (infinite recursion)
- **Pending feature request** (`Chat Bot folding.txt`): Make the chat UI's entire agent process foldable — thinking, tool usage, messages — like ChatGPT/Copilot. Currently only tool calls are foldable. Also agent answers are truncated and should output more text.

## Current status (verified 2026-08-07)
- 475 checks pass (`python tests/test_ipp_platform.py`) — incl. strict JSON completeness (full schema tree), channel-scoped recall integrity (I^out/I^in re-wired, sibling untouched I14), add_channel never rebuilds siblings
- Live run OK: 19 nodes / 20 channels registered, internal edge dispatched (default→supervision), KG/tool/persistence/UI ops work, 20 channel audit chains verify
- Web API OK: /api/ipp/nodes (per-channel info), /api/ipp/audit; codex boot OK
