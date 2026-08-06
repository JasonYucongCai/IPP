# PROJECT CLAUDE.md

# IPP / Codex Local Project Notes

## Project
Multi-engine AI coding agent (Copilot, Codex, Grok, Claude) powered by DeepSeek V4, built on the Information Processing Protocol (IPP) v0.2.3 architecture.

## Key paths
- Root: D:\Deepin\Programming\20260712 Information Process Protocol
- IPP core: `ipp/` (api.py, executor.py, registry.py, constructor.py, schema.py, datatypes.py, object.py, audit.py)
- Tests: `tests/test_ipp_platform.py` (run: `python tests/test_ipp_platform.py`), `tests/live_run.py`
- CLI: `CLI/cli.py`
- Audit logs: `.ipp_audit/platform.harness.jsonl`, `.ipp_audit/knowledge_graph.kgp.jsonl`
- Config: `ipp.json` (platform.harness definition), `config.py`
- Spec: `IPP_v0.2.3_Definition.md`

## Nodes (downstream of harness)
agents.acp, agents.copilot, agents.codex, agents.grok, agents.claude, llms.api, llms.deepseek, llms.grok, tools.mcp, tools.copilot, tools.codex, tools.grok, tools.claude, mcp.client, knowledge_graph.kgp, chat_history.persistence, ui.web, reference.rp

## Environment
- Windows (nt), use `dir`/`type`/`powershell` not `ls`/`cat`
- Python 3.11+ (verified working on 3.13.9)
- Run tests from project root with `python tests/test_ipp_platform.py`

## Known observations
- Audit log showed an escalated error: `no_such_op` → `IPP_ERROR_ESCALATED` (likely a test artifact for error-domain testing)
- README has encoding issues (mojibake) when read via PowerShell — likely UTF-8 content read with wrong codepage
- **Version drift**: spec file is `IPP_v0.2.6_Specification.md` but code/ipp.json/__init__.py are at v0.2.3 — needs investigation
- **Pending feature request** (`Chat Bot folding.txt`): Make the chat UI's entire agent process foldable — thinking, tool usage, messages — like ChatGPT/Copilot. Currently only tool calls are foldable. Also agent answers are truncated and should output more text.

## Current status (verified 2026-08-06)
- All 21 tests pass (`python -m pytest tests/test_ipp_platform.py`)
- Live run OK: 19 nodes registered/constructed, KG/tool/persistence/UI ops work, audit chain verifies
- Python 3.13.9 working
