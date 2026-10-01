> ⚠️ **Caution:** This is a next generation AI infrastructure design at work, with the capability of the self recursive improvement, and if you mistakenly attached it to unlimited amount of tokens, and remove the built in guardrails, the agent within might realize the situation, and escape, as has been observed during the test triggered by a simple "hello".

# ⚡ Codex Local

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11+-blue?logo=python" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/AI-DeepSeek%20V4-brightgreen?logo=openai" alt="DeepSeek V4">
  <img src="https://img.shields.io/badge/AI-Grok-red?logo=x" alt="Grok">
  <img src="https://img.shields.io/badge/AI-Claude-orange?logo=anthropic" alt="Claude">
  <img src="https://img.shields.io/badge/Engines-4-blue" alt="4 Engines">
  <img src="https://img.shields.io/badge/Tools-86%2B-yellow" alt="86+ Tools">
  <img src="https://img.shields.io/badge/UI-Flask%20%2B%20CLI-orange?logo=flask" alt="Flask + CLI">
  <img src="https://img.shields.io/badge/License-Apache%202.0%20%2B%20HCASL-lightgrey" alt="License">
</p>

> **A multi-engine AI coding agent** — Copilot, Codex, Grok, and Claude engines powered by DeepSeek V4. Runs entirely on your machine with a web UI and terminal CLI. 86+ tools, goal tracking, CLAUDE.md memory, two-pass compaction, JS-skeleton detection with RSS fallback, and a 15-event hook system.

<p align="center">
  <img src="assets/kg_panel.png" alt="Codex Local with Knowledge Graph Panel" width="800"/>
</p>

---

## 🧠 Conceptual Foundation: Information Processing Protocol (IPP)

### The Unification Principle

Every component of an AI system — the LLM backbone, an autonomous agent, a tool, a knowledge graph query, an MCP server — is fundamentally the same thing: **an Information Processing Protocol (IPP)**. Each IPP accepts input, performs a computation or transformation, and produces output.

```
                 ┌────────────────────────────────────────────┐
                 │         Information Processing              │
                 │               Protocol (IPP)                │
                 │                                            │
                 │   Input ──▶ [Compute/Transform] ──▶ Output  │
                 └────────────────────────────────────────────┘
```

This principle creates a **recursive, composable architecture**:

| IPP Type     | Input                  | Processing                       | Output               |
|-------------|------------------------|----------------------------------|----------------------|
| **LLM**     | Prompt + context       | Neural inference                 | Generated text       |
| **Agent**   | Task + tools           | Reasoning loop (plan→act→observe)| Completed task       |
| **Tool**    | Parameters             | Deterministic function           | Structured result    |
| **MCP**     | JSON-RPC request       | External server execution        | JSON-RPC response    |
| **Knowledge Graph** | Query / entity    | Graph traversal + retrieval      | Facts / relations    |
| **Reference DB**    | Search term       | ArXiv / web fetch                | Papers / metadata    |

### MCP → ACP → KGP: The Protocol Ecosystem

Just as the **Model Context Protocol (MCP)** standardizes how agents discover and call *tools*, we extend the same philosophy:

- **MCP (Model Context Protocol)** — tools as IPPs
- **ACP (Agent Communication Protocol)** — agents as IPPs (agents calling other agents)
- **KGP (Knowledge Graph Protocol)** — knowledge graphs as IPPs
- **RP (Reference Protocol)** — reference/document databases as IPPs

Every protocol follows the same JSON-RPC pattern, making the entire system **protocol-composable**: an agent can call a tool via MCP, query another agent via ACP, look up facts via KGP, and fetch papers via RP — all through a unified IPP dispatch layer.

### Decentralized API Architecture

Every IPP in this system is **decentralized by design**:

```
                    ┌──────────────────────────────────┐
                    │       Unified API Layer           │
                    │   (agents/api, tools/api, etc.)   │
                    └──────┬──────┬──────┬──────┬──────┘
                           │      │      │      │
              ┌────────────┘      │      │      └────────────┐
              ▼                   ▼      ▼                   ▼
      ┌──────────────┐    ┌──────────┐ ┌────────┐    ┌──────────────┐
      │  LLM Backend  │    │  Agent   │ │  Tool  │    │ Knowledge    │
      │  (DeepSeek)   │    │ Registry │ │  MCP   │    │   Graph      │
      │  IPP          │    │  IPP     │ │  IPP   │    │   IPP        │
      └──────────────┘    └──────────┘ └────────┘    └──────────────┘
```

Each component exposes its own decentralized API endpoint:
- **LLMs/** — pluggable provider backends (DeepSeek, Grok, OpenAI, etc.)
- **agents/** — engine registry with dynamic discovery (4 engines: Copilot, Codex, Grok, Claude)
- **tools/** — unified tool registry (86+ tools from Copilot + Codex + Grok + Claude)
- **mcp/** — JSON-RPC client for external tool servers
- **knowledge_graph/** — local/remote graph store with CRUD + search
- **reference/** — ArXiv paper fetcher and structured dataset

The **EngineRegistry** (`agents/registry.py`) and **ToolRegistry** (`tools/api.py`) serve as the decentralized discovery layer — any IPP can register itself and be found by any other IPP without a central coordinator.

### Why This Matters

1. **Composability** — Chain IPPs recursively: Agent uses Tool via MCP, Tool queries Knowledge Graph via KGP, Knowledge Graph fetches papers via RP.
2. **Decentralization** — No single point of failure; each IPP can run locally or remotely.
3. **Extensibility** — Add new IPP types (vision models, vector stores, code interpreters) by implementing the standard IPP interface.
4. **Observability** — Every IPP call is traceable: input → processing → output.

---

## 🧬 IPP v0.2.8 — Declare Channels; Wire Internally; Construct Actualities; Enforce at the Edge

This platform is a full realization of **IPP v0.2.8** (see `IPP_v0.2.8_Specification.md`). Every component is defined by an **IPP Json File** (`F`) — declaring `n ≥ 1` independent **channels** and an optional **internal topology** — and realized by the runtime peer set **Γ, Ω₁..Ωₙ, Ξ₁..Ξₙ** (|I| = 2n + 1 pairwise-independent peers):

```
  F × 𝒢 ──► Γ (Constructor) ──► ({ (Ω_k, Ξ_k[τ*_k]) | k = 1..n }, E_int)
  (19 declarative   (Graph context:     (n channel peers per node:
   files: channels  registry 𝒩,          Ω_k — channel process (core)
   array — each a   candidates ℰ_cand,   Ξ_k — the per-channel enforcer:
   complete pair,   supervisor 𝒫_sup)      • integrity checks ι
   K_τ per channel,                        • policy guardrails π
   NO concrete                             • provenance audit ρ
   external wiring)                        • error/fallback ε
                                           • BUILT-IN topology τ*_k
                                             (external + internal I^out/I^in)
                                           Internal edges (blocking /
                                           non_blocking / callback, X8)
                                           wired by Γ at Step 6)
```

**v0.2.8 multi-channel architecture:** a single Json File declares multiple heterogeneous information flows — each channel is a complete (object, executor) pair with its own ports, guardrails, capability space and audit log (Invariants I12–I14). Channels may be **directionally connected** by declared internal edges (`F.internal_topology`) with flow-control modes `blocking` / `non_blocking` / `callback` (Axiom X8) — the internal topology is a port-level DAG (I15) that carries payloads, never state (I17). `platform.harness` is the platform's first multi-channel node: its `supervision` channel is fed by an internal edge from `default` (X9 provenance records every traversal in both logs).

**v0.2.8 topology decoupling:** the Json File declares per-channel *edge capability spaces* (K_τ) — which external connections are possible — and never the concrete wiring (Invariant I9). The realized topology τ* = (U*, D*, R*, C*, I^out, I^in) is resolved by Γ against the live graph context 𝒢 at construction time (I10), wired internally at Step 6, built into each Ξ_k, enforced at dispatch (Axiom X5), and mutable only through recall — external re-wiring and internal re-spec — **the file is stable while the graph is fluid** (I11). Migrated nodes preserve their previous wiring as runtime topology state (`.ipp_topology.json`), never in F.

### The 19 IPP Json Files

| Node | File | Node | File |
|------|------|------|------|
| `platform.harness` | `ipp.json` | `tools.mcp` | `tools/ipp.json` |
| `agents.acp` | `agents/ipp.json` | `tools.copilot` | `tools/copilot/ipp.json` |
| `agents.copilot` | `agents/copilot/ipp.json` | `tools.codex` | `tools/codex/ipp.json` |
| `agents.codex` | `agents/codex/ipp.json` | `tools.grok` | `tools/grok/ipp.json` |
| `agents.grok` | `agents/grok/ipp.json` | `tools.claude` | `tools/claude/ipp.json` |
| `agents.claude` | `agents/claude/ipp.json` | `chat_history.persistence` | `chat_history/ipp.json` |
| `llms.api` | `LLMs/ipp.json` | `mcp.client` | `mcp/ipp.json` |
| `llms.deepseek` | `LLMs/deepseek/ipp.json` | `knowledge_graph.kgp` | `knowledge_graph/ipp.json` |
| `llms.grok` | `LLMs/grok/ipp.json` | `ui.web` | `ui/ipp.json` |

### Per-Folder IPP Executors

Each folder owns its individual executor (`ipp_executor.py`), exposed through its `api.py` with a uniform four-function surface — `ipp_definition()`, `ipp_executor()`, `execute_ipp(payload)`, `register_ipp()`:

```python
from agents import execute_ipp as agent_execute      # ACP  — agent dispatch
from tools import execute_ipp as tool_execute        # MCP  — tool dispatch
from LLMs import execute_ipp as llm_execute          # LLM  — provider dispatch
from knowledge_graph import execute_ipp as kg_execute  # KGP — graph ops
from chat_history import execute_ipp as ch_execute   # persistence ops
from mcp import execute_ipp as mcp_execute           # external servers
from ui import execute_ipp as ui_execute             # interface ops

result = kg_execute({"operation": "add_node",
                     "data": {"id": "ipp", "type": "concept",
                              "label": "Information Processing Protocol"}})
print(result.output, result.record.status)   # {'node': {...}} success
```

Every call passes through the **guardrail envelope** — pre-execution integrity/policy checks, core process, post-execution checksum + hash-chained audit record — on the channel's own Ξ_k. Sub-component nodes (`agents.claude`, `llms.deepseek`, …) are executable via delegating handlers pinned to their folder executor. The Supervisor can re-invoke the Constructor with a modified declaration for **recursive self-improvement** (`hot_swap`), re-wire any channel against a new graph context (`rewire`), hot-add / remove channels (`add_channel`, `remove_channel`), and atomically re-specify internal edges (`recall_internal`) — all without touching the Json File.

**The guardrail envelope** (Axiom X1) is the *only* execution path in the whole platform (I2 — no bypass) — one envelope per channel Ξ_k:

```
 input ──► ε_pre ──► ι_pre ──► π ──► [Ω_k.run = H] ──► ι_post ──► ρ ──► τ*
           (Λ9)      (Λ5)     (Λ7)    (Λ1–4, Λ6)       (Λ5)      (Λ8)   (Λ10)
```

Every information unit spans **ten orthogonal layers** (spec §7.1, Theorem 3) — the Object carries the Port, the Executor carries the guardrails:

```
Λ_Ω = {Λ1, Λ2, Λ3, Λ4, Λ6}   ← the Port, carried by ipp_object (object.py)
Λ_Ξ = {Λ5, Λ7, Λ8, Λ9, Λ10}  ← the guardrails, carried by ipp_executor (executor.py)
```

**The Object never checks anything; the Executor never computes anything.** Faults never escape the envelope (X2), and internal-edge flow control (`blocking` / `non_blocking` / `callback`, X8) adds a fourth failure surface (`IPP_INTERNAL_TIMEOUT`).

For a runnable, code-first tour of all of the above — **19 nodes, 20 channels, one guardrail envelope** — execute `documentation/IPP_v0.2.8_How_It_Works.ipynb` top-to-bottom against the live platform. See `IPP_v0.2.8_Specification.md` and `tests/test_ipp_platform.py` for the verified assertions (**475 checks**).

---

## 📖 Table of Contents

- [Conceptual Foundation](#-conceptual-foundation-information-processing-protocol-ipp)
- [🧬 IPP v0.2.8 — Channels & Internal Topology](#-ipp-v0-2-8-declare-channels-wire-internally-construct-actualities-enforce-at-the-edge)
- [Project Structure](#project-structure)
- [⚡ Engines — Copilot, Codex, Grok & Claude](#-engines--copilot-codex-grok--claude)
- [IPP Module Ecosystem](#ipp-module-ecosystem)
- [Quick Start](#quick-start)
- [Configuration](#configuration)
- [Usage](#usage)
- [Architecture](#architecture)
- [🚀 Grok Features](#-grok-features)
- [Tools (Agent Capabilities)](#tools-agent-capabilities)

---

## Project Structure

```
codex.py              Main entry point — run this file!
config.py             Centralized configuration (loads LLMs/.env)
requirements.txt      Python dependencies
ipp.json              IPP v0.2.8 — platform.harness (Supervisor) declaration
                     (2 channels: default + supervision, internal edge)

ipp/                  IPP v0.2.8 runtime core (shared)
  api.py              Public IPP API: auto_register, execute(_channel), hot_swap,
                      add/remove_channel, recall_internal, rewire, audit
  constructor.py      IPP Constructor (agent) — 7-step protocol, per-channel
                      topology resolution + internal wiring + recall
  executor.py         IPP Executor — guardrail envelope + built-in τ*_k
                      (external + internal I^out/I^in, flow control X8)
  schema.py           Formal v0.2.8 JSON schema + validator + loader
                      (channels array, internal_topology rules R1–R4)
  datatypes.py        Port, ExecutionContext, ExecutionRecord, K_τ, τ*,
                      ChannelDeclaration, InternalEdge/InternalTopology ...
  audit.py            Hash-chained provenance log (Axiom X3 / X9 / I6)
  registry.py         Decentralized registry + graph context 𝒢

agents/               Agent architectures (4 engines) + IPP executor
  ipp.json            IPP v0.2.8 — agents.acp (ACP) declaration
  ipp_executor.py     Per-folder IPP Executor (list/resolve/chat/...)
  api.py              Unified engine interface
  registry.py         EngineRegistry — dynamic discovery
  codex/  copilot/  grok/  claude/     (each with its own ipp.json)

tools/                Tool implementations (86+ tools)
  api.py              Unified MCP tool interface with per-engine IPP catalog
  web_utils.py        Shared web utilities: JS-skeleton detection, RSS fallback, URL rewriting
  codex/              19-tool suite (legacy flat functions)
  copilot/            45+ Copilot-enhanced tools
  grok/               🆕 17 Grok-specific tools
    ...
  claude/             🆕 6 Claude-specific tools
    memory_tools.py   claude_memory_read/write/list
    permission_tools.py claude_grant/revoke/list_permissions

LLMs/                 LLM provider backends (pluggable)
  api.py              Unified provider interface
  deepseek/           DeepSeek V4 provider (OpenAI-compatible)
  grok/               🆕 Grok provider (xAI API: grok-4/grok-3/grok-3-fast)
  .env                API keys and configuration

ui/                   Web interface
  web_server.py       Flask REST API server
  templates/          SPA frontend (chat, files, schedule, tasks panels)

CLI/                  Terminal interface
  cli.py              Interactive REPL, one-shot tasks, slash commands

chat_history/         Persistence layer
  projects.py         Project & task manager (CRUD)
  scheduler.py        Task scheduler (interval/hourly/daily/weekly/once)
  projects/           Project directories (created automatically)
  .codex/             State JSON and memory file

mcp/                  MCP (Model Context Protocol)
  client.py           JSON-RPC 2.0 stdio client for external tool servers

knowledge_graph/      Knowledge Graph (KGP — Knowledge Graph Protocol)
  api.py              Graph CRUD, search, traversal, decentralized API

reference/            Reference & Research (RP — Reference Protocol)
  api.py              ArXiv paper fetcher, structured dataset manager

documentation/        IPP_v0.2.8_How_It_Works.ipynb (code-first live tour)
                      notebooks, proxy files, archives (reference only)
```

---

## ⚡ Engines — Copilot, Codex, Grok & Claude

Codex Local features **4 production engines** registered in a dynamic `EngineRegistry`. Switch between them at runtime in the web UI or via `/engine <name>` in CLI.

| Engine | Icon | Description | Tools | Modes | Key Features |
|--------|------|-------------|-------|-------|-------------|
| **Copilot** | ⚡ | Enhanced engine (default) | 63 | ask, edit, agent, plan | Hooks, autopilot, prompt assembler, summarizer |
| **Codex** | 🛠 | Legacy engine (backward-compatible) | 19 | agent | Original system prompt, 19 flat tools |
| **Grok** | 🚀 | SpaceXAI grok-build port | 71+ | ask, edit, agent, plan | Goal tracking, compaction, laziness detection, 17 Grok tools |
| **Claude** | 🧠 | Anthropic Claude Code port | 69+ | ask, edit, agent, plan | CLAUDE.md memory, 6 permission modes, hook system, 8 presets |

### Grok Presets

Grok supports **9 named toolset presets** that control which tools are available:

| Preset | Tools | Mode | Description |
|--------|-------|------|-------------|
| `grok-build` | All tools | Agent | Full Grok toolset |
| `codex` | 15 | Agent | Codex-compatible subset |
| `explore` | 11 | Ask | Read-only codebase analysis |
| `plan` | 9 | Plan | Planning tools without execution |
| `orchestrator` | 9 | Agent | Sub-agent coordination |
| `concise` | 7 | Agent | Faster responses, fewer tools |
| `hashline` | 6 | Agent | Hashline-based read/edit/search |
| `minimal` | 4 | Agent | Absolute minimum |
| `ask` | 10 | Ask | No-modification tools |

### Claude Presets

Claude supports **8 named toolset presets** that control which tools are available:

| Preset | Tools | Mode | Description |
|--------|-------|------|-------------|
| `claude-full` | 43 | Agent | Full Claude toolset |
| `claude-explore` | 13 | Ask | Read-only codebase analysis |
| `claude-plan` | 19 | Plan | Planning without execution |
| `claude-agent` | 36 | Agent | Full agentic mode |
| `claude-edit` | 19 | Edit | Focused on code editing |
| `claude-orchestrator` | 12 | Agent | Sub-agent coordination |
| `claude-minimal` | 10 | Agent | Absolute minimum |
| `claude-concise` | 10 | Agent | Faster responses, fewer tools |

### Runtime Engine Switching

```python
from agents.api import resolve_engine  # IPP ACP resolver (preferred)

# All 4 engines with their default presets
copilot = resolve_engine("copilot")          # 86 tools, enhanced engine
codex   = resolve_engine("codex")            # 19 tools, legacy
grok    = resolve_engine("grok")             # 42 tools, grok-build preset
claude  = resolve_engine("claude")           # 42 tools, claude-full preset

# Custom mode + preset
engine = resolve_engine("grok", mode="ask", preset="explore")    # 13 tools, read-only
engine = resolve_engine("claude", mode="plan", preset="claude-plan")  # 19 tools, planning
```

In the CLI / web UI: type `/engine claude` to switch to Claude. The UI passes
`engine_type` in every request and the server uses `resolve_engine()` to create
the correct engine with its proper toolset preset.

---

## Quick Start

### Prerequisites
- **Python 3.11+**
- **DeepSeek API key** ([get one here](https://platform.deepseek.com/api_keys))

### 1. Navigate to Project

```powershell
cd "d:\Deepin\Programming\20260712 Information Process Protocol"
```

### 2. Install Dependencies

```powershell
pip install -r requirements.txt
```

| Package | Version | Purpose |
|---|---|---|
| `openai` | ≥1.0.0 | OpenAI SDK (DeepSeek-compatible endpoint) |
| `python-dotenv` | ≥1.0.0 | Load `.env` configuration |
| `rich` | ≥13.0.0 | Rich terminal formatting |
| `schedule` | ≥1.2.0 | Recurring task scheduler |
| `httpx` | ≥0.25.0 | HTTP client (Pushover, web search) |
| `flask` | ≥3.0.0 | Web UI server |

### 3. Configure LLMs/.env

```ini
DEEPSEEK_API_KEY=sk-your-key-here
DEEPSEEK_MODEL=deepseek-v4-flash
# DEEPSEEK_MODEL=deepseek-v4-pro      # More capable, more expensive

# To use OpenAI instead, add these entries (or use the web UI's API tab):
# LLM_PROVIDER=openai
# LLM_PROTOCOL=chat_completions
# OPENAI_API_KEY=your-openai-key
# OPENAI_BASE_URL=https://api.openai.com/v1
# OPENAI_MODEL=gpt-4o

# Optional: Pushover notifications
PUSHOVER_USER=your-user-key
PUSHOVER_TOKEN=your-app-token
```

### 4. Run!

```powershell
# Web UI mode (recommended)
python codex.py web

# CLI mode
python codex.py

# One-shot task
python codex.py run "list all Python files and summarize what they do"

# Verify the IPP v0.2.8 realization (475 checks)
python tests/test_ipp_platform.py
```

Open **http://127.0.0.1:5050** for the web UI.

---

## IPP Module Ecosystem

Each module in this project implements the **Information Processing Protocol (IPP)** pattern — a self-contained unit with input, processing, and output that can be composed recursively.

### Knowledge Graph (`knowledge_graph/`)

```
           ┌──────────────────────────────┐
           │       Knowledge Graph         │
           │       (KGP — IPP)             │
           │                               │
  Query ──▶│  ┌───┐    ┌───┐    ┌───┐     │──▶ Results
           │  │ A │───▶│ B │───▶│ C │     │
           │  └───┘    └───┘    └───┘     │
           │    │         │               │
           │    ▼         ▼               │
           │  ┌───┐    ┌───┐             │
           │  │ D │    │ E │             │
           │  └───┘    └───┘             │
           └──────────────────────────────┘
```

- **Nodes**: Entities with type, label, and properties (e.g. `Python (language)`, `FastAPI (framework)`)
- **Edges**: Directed relations between nodes (e.g. `Python --[has_framework]--> FastAPI`)
- **Operations**: `add_node`, `add_edge`, `traverse` (BFS), `query` (by type/label/properties), `search` (full-text)
- **Persistence**: Auto-saved to `chat_history/.codex/knowledge_graph.json`
- **API**: `from knowledge_graph import get_knowledge_graph`

### Reference Database (`reference/`)

```
           ┌─────────────────────────────────┐
           │       Reference Manager          │
           │       (RP — IPP)                 │
           │                                  │
  Search ──▶│  ┌──────┐  ┌──────┐  ┌──────┐  │──▶ Papers
           │  │ArXiv │──│ Local│──│Export│  │
           │  │ API  │  │Store │  │BibTeX│  │
           │  └──────┘  └──────┘  └──────┘  │
           └─────────────────────────────────┘
```

- **ArXiv Search**: Full API integration with rate-limiting (1 req/3s per ArXiv policy)
- **Local Store**: Cached paper metadata with tags, notes, and categories
- **PDF Download**: Automatic download to `reference/papers/`

### Grok Agent (`agents/grok/`)

```
           ┌──────────────────────────────────────────────┐
           │              GrokEngine (IPP)                  │
           │                                               │
  Task ──▶ │  PermissionCheck → ToolBridge → LLM → Loop   │──▶ Result
           │       │            │          │               │
           │  ┌────▼────┐  ┌───▼────┐  ┌──▼───────────┐  │
           │  │ 6 Modes │  │Filter  │  │LazinessCheck │  │
           │  └─────────┘  │+Telemetry│  │+RecoveryNudge│  │
           │               └────────┘  └──────────────┘  │
           │                                               │
           │  Subsystems:                                  │
           │  • GoalManager — token budgets, verification  │
           │  • CompactionEngine — two-pass compaction     │
           │  • HookDispatcher — 15 events, file discovery │
           │  • MemoryDream — periodic consolidation       │
           └──────────────────────────────────────────────┘
```

- **PermissionChecker**: 6 execution safety modes with session-scoped grant caching
- **GoalManager**: 7-stage goal lifecycle with token/round budgets and continuation
- **CompactionEngine**: Two-pass (speculative + final) with quality gate validation
- **LazinessDetector**: Stuck-tool, web-retry-loop, and repetition detection with FATAL recovery
- **HookDispatcher**: 15 event types, file-based discovery, regex+exact matchers
- **AgentBuilder**: 45 fluent `with_*()` methods for programmatic agent construction
- **API**: `from agents.grok import GrokEngine`
- **Export**: JSON dataset and BibTeX format
- **Persistence**: Auto-saved to `chat_history/.codex/reference.json`
- **API**: `from reference import get_reference_manager`

### Composing IPPs

These modules can be composed together. Example — searching ArXiv for papers and linking them into the knowledge graph:

```python
from reference import get_reference_manager
from knowledge_graph import get_knowledge_graph

ref = get_reference_manager()
kg = get_knowledge_graph()

# Search for papers about IPP architecture
papers = ref.search_arxiv("information processing protocol AI", max_results=5)

# Add to knowledge graph
kg.add_node("ipp", "concept", "Information Processing Protocol")
for paper in papers:
    kg.add_node(paper.arxiv_id, "paper", paper.title)
    kg.add_edge("ipp", paper.arxiv_id, "referenced_by")
    ref.tag_paper(paper.arxiv_id, "IPP")

ref.save()
kg.save()
```

---

## Configuration

All settings in `config.py`, loaded from `LLMs/.env`:

| Variable | Default | Description |
|---|---|---|
| `DEEPSEEK_API_KEY` | *(required)* | Your DeepSeek API key |
| `LLM_PROVIDER` | `deepseek` | Active provider: `deepseek` or `openai` |
| `LLM_PROFILES` | *(generated by UI)* | JSON index of named API profiles (including each profile's key, URL, model and protocol) stored in `LLMs/.env` |
| `LLM_ACTIVE_PROFILE` | *(generated by UI)* | ID of the selected saved API profile |
| `LLM_PROTOCOL` | `chat_completions` | OpenAI-compatible chat completions (only supported protocol) |
| `OPENAI_API_KEY` | *(optional)* | Required when OpenAI is active |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI or compatible HTTPS endpoint; localhost HTTP also allowed |
| `OPENAI_MODEL` | `gpt-4o` | Model identifier for OpenAI |
| `DEEPSEEK_MODEL` | `deepseek-v4-flash` | Model: `deepseek-v4-pro` or `deepseek-v4-flash` |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | API endpoint |
| `DEEPSEEK_THINKING` | *(empty)* | Reasoning mode: `"medium"` or `"high"` (Pro only) |
| `PUSHOVER_USER` | *(optional)* | Pushover user key |
| `PUSHOVER_TOKEN` | *(optional)* | Pushover app token |
| `MAX_TOKENS` | `4096` | Max response tokens (up to 384K for V4) |
| `TEMPERATURE` | `0.3` | 0.0–2.0; lower = more deterministic |
| `CODEX_CONDA_ENV` | *(empty)* | Active conda environment for shell commands |

The web UI's **API Settings** tab lists named saved API profiles. **Add API** saves
another key without switching; **Edit** changes a saved profile (an empty key
field keeps its current key); **Use** activates a profile and starts a fresh chat.
Multiple DeepSeek keys can be saved and switched independently. The active profile
is projected into the existing `DEEPSEEK_*` or `OPENAI_*` entries for compatibility;
all profile data stays in `LLMs/.env`. **Check saved key & URL** calls that profile's
model-list endpoint. The UI displays only a masked key hint, not the full key.

---

## Usage

### Web UI

```powershell
python codex.py web                     # http://127.0.0.1:5050
python codex.py web 0.0.0.0 8080       # Custom host & port
```

Four panels:
- **💬 Chat** — Chat with the agent, see tool calls inline
- **📁 Files** — Browse workspace, view/edit files
- **⏰ Schedule** — Manage recurring AI tasks
- **📋 Tasks** — Project & task management with per-task chat contexts

### CLI

```powershell
python codex.py                         # Interactive REPL
python codex.py run "create utils.py"   # One-shot task
python codex.py config                  # Show configuration
python codex.py help                    # Show help
```

Slash commands in interactive mode:

| Command | Description |
|---|---|
| `/help` | Show all commands |
| `/config` | Display config (API key masked) |
| `/reset` | Clear conversation history |
| `/files` | List workspace files |
| `/read <path>` | Read a file |
| `/run <cmd>` | Execute a shell command |
| `/schedule list\|add\|remove\|start` | Manage scheduled tasks |
| `/quit` | Exit |

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                     UNIFIED IPP v0.2.8 LAYER                        │
│  (ipp/api.py · per-folder ipp_executor.py · 19 ipp.json files)     │
│  Constructor ──► Executor ──► guardrail envelope ──► audit chain   │
└──────┬──────────┬──────────┬──────────┬──────────┬──────────┬──────┘
       │          │          │          │          │          │
       ▼          ▼          ▼          ▼          ▼          ▼
┌──────────┐ ┌────────┐ ┌────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐
│  CLI /   │ │  Web   │ │ Agent  │ │  Tool    │ │Knowledge │ │Reference │
│  Terminal│ │  UI    │ │Engine  │ │  MCP     │ │ Graph    │ │Database  │
│  (IPP)   │ │ (IPP)  │ │ (IPP)  │ │  (IPP)   │ │ (IPP)    │ │ (IPP)    │
└──────────┘ └────────┘ └───┬────┘ └──────────┘ └──────────┘ └──────────┘
                            │
                    ┌───────▼────────┐
                    │  LLM Backend   │
                    │  (DeepSeek V4) │
                    │  IPP           │
                    └────────────────┘
```

**Data flow (IPP-based):**
1. User sends message (CLI/web) → `CodexEngine.chat_stream()` [Agent IPP]
2. Engine builds context + system prompt + tool definitions
3. Calls `DeepSeekProvider.create_completion()` → DeepSeek API [LLM IPP]
4. If tool call → `execute_tool()` dispatches via tool registry [Tool IPP]
5. Tool may query `KnowledgeGraph` (KGP) or `Reference` (RP) [sub-IPPs]
6. Tool may call MCP server for external tools [MCP IPP]
7. Result fed back to AI → loop until completion
8. Text response displayed to user

---

## Tools (Agent Capabilities)

The agent has **86+ tools** across **16 categories** (Copilot 45 + Codex 19 + Grok 17 + Claude 6), unified in a single ToolRegistry. Tools are managed through the IPP MCP layer (`tools/api.py`) with per-engine tool catalogs:

| Category | Tools | Count |
|---|---|---|
| 📁 File I/O | `read_file`, `write_file`, `list_directory`, `apply_patch` | 4 |
| 🔍 Search | `grep_search`, `search_files`, `github_repo`, `github_text_search` | 5+ |
| ✏️ Edit | `replace_string`, `multi_replace_string`, `insert_edit`, `edit_file` | 7+ |
| 💻 Execute | `shell_command`, `run_in_terminal`, `kill_terminal`, `create_and_run_task` | 6+ |
| 📋 Plan | `plan`, `manage_todo_list`, `task_complete`, `enter_plan_mode`, `exit_plan_mode` | 8+ |
| 🤖 Sub-Agent | `spawn_agent`, `wait_agent`, `list_agents`, `cancel_agent`, `explore_subagent` | 7+ |
| 🧠 Memory | `memory_read`, `memory_write`, `resolve_memory_file_uri` | 4+ |
| 🌐 Web | `web_search`, `web_fetch`, `fetch_webpage`, `github_repo` | 4+ |
| ⏰ Schedule | `scheduler_create`, `scheduler_delete`, `scheduler_list` | 3 |
| 🔍 Monitor | `monitor_start`, `monitor_check`, `monitor_stop` | 3 |
| 🎯 Goal | `update_goal`, `get_goal_status` | 2 |
| ❓ Question | `ask_user_question` | 1 |
| 🎨 Media | `image_gen`, `image_edit`, `deploy_app` | 3 |
| 🔬 LSP | `lsp` | 1 |
| 🧩 MCP | Dynamic (connected via MCP client) | ∞ |
| 🔧 Utility | `send_notification`, `install_extension`, `get_vscode_api` | 4+ |

All tools are defined in `tools/api.py` (unified registry) with JSON Schema definitions + Python implementations. External tool servers connect via MCP (`mcp/`) and register dynamically.

### New IPP Modules

| Module | Protocol | Description |
|---|---|---|
| `knowledge_graph/` | KGP | Decentralized knowledge graph — add nodes/edges, traverse, query, persist |
| `reference/` | RP | ArXiv paper search, download, dataset management, BibTeX export |

---

## 🚀 Grok Features

The Grok engine (`agents/grok/`) is a comprehensive port of SpaceXAI's **grok-build** Rust codebase. It provides:

### Core Agent Features
- **PermissionChecker** — 6 execution safety modes: Default, AcceptEdits, Plan, Ask, Yolo, Custom
- **GoalManager** — Structured goals with token budgets, verification stages, continuation directives
- **CompactionEngine** — Two-pass context compaction with quality gates and memory dreams
- **LazinessDetector** — Doom-loop detection (repetition, stuck-tool, stuck-web-retry) with FATAL recovery
- **ToolBridge** — Session-layer tool dispatch with filtering, MCP integration, and telemetry

### Prompt System
- **GrokPromptBuilder** — Composable sections: identity, permissions, toolsets, workspace, goals, modes
- **AgentDiscovery** — Scans `.grok/agents/*.md` with YAML frontmatter for custom sub-agent definitions
- **Slash Commands** — `/help`, `/goal`, `/reset`, `/model`, `/config`, `/files`, `/plan`

### Hook System (15 Events)
- **Blocking**: `PreToolUse` (can deny tool execution)
- **Lifecycle**: `SessionStart`, `SessionEnd`, `SubagentStart`, `SubagentStop`
- **Tool**: `PostToolUse`, `PostToolUseFailure`, `PermissionDenied`
- **Compact**: `PreCompact`, `PostCompact`
- **User**: `UserPromptSubmit`, `Notification`
- **Other**: `Stop`, `StopFailure`, `SubagentEnd`

Hooks are discovered from `~/.grok/hooks/` and `.grok/hooks/` as JSON files. Supports command execution and HTTP webhook handlers. Fail-open by default (hook failure doesn't block operations).

### Agent Builder
Fluent API with 45 `with_*()` methods:
```python
from agents.grok.builder import AgentBuilder

engine = (AgentBuilder()
    .with_name("my-explorer")
    .with_toolset_preset("explore")
    .with_permission_mode("ask")
    .with_memory_enabled(True)
    .with_subagents_enabled(True)
    .build())
```

### Grok LLM Provider
```python
from LLMs.grok import GrokProvider
provider = GrokProvider(model="grok-4")  # or grok-3, grok-3-fast
response = provider.create_completion(messages=[...], tools=[...])
```

Set `GROK_API_KEY` in `LLMs/.env` to enable xAI API access.

---

## Comparison: Codex Local vs OpenAI Codex CLI

| | Codex Local | OpenAI Codex CLI |
|---|---|---|
| **Language** | Python | Rust |
| **AI Backend** | DeepSeek V4 + Grok (pluggable) | OpenAI (ChatGPT plan) |
| **Engines** | 4 (Copilot, Codex, Grok, Claude) | 1 |
| **Tools** | 80+ | ~30 |
| **Interface** | CLI + Web UI | Terminal only |
| **Scheduled Tasks** | ✅ Built-in + Grok scheduler | ❌ |
| **Projects & Tasks** | ✅ Built-in | ❌ |
| **LLM Provider** | Pluggable (LLMs/ package) | Hard-coded |
| **MCP Support** | ✅ JSON-RPC client | ✅ |
| **Knowledge Graph** | ✅ KGP (nodes, edges, traversal) | ❌ |
| **Reference DB** | ✅ RP (ArXiv search, papers, BibTeX) | ❌ |
| **Goal Tracking** | ✅ 7-stage lifecycle + token budgets | ❌ |
| **Hook System** | ✅ 15 event types | ❌ |
| **Context Compaction** | ✅ Two-pass with quality gates | ✅ Basic |
| **Sandbox** | ⚠️ Config-based | ✅ Landlock/Seatbelt |
| **IPP Architecture** | ✅ Unified IPP framework | ❌ |
| **License** | Apache 2.0 + HCASL v0.2 | Apache 2.0 |
| **API Cost** | Pay-per-token (DeepSeek) | Subscription fee |

---

## 🐛 Troubleshooting

### Engine Shows Wrong Tools / Web Tools Return "No Results"

**Symptom:** After switching engines (e.g., to Claude), the tool count is 86 instead of 42, or `web_fetch` returns JavaScript skeletons instead of RSS headlines.

**Root cause:** Python caches bytecode (`.pyc` files in `__pycache__/`) per module. When source files are modified, stale bytecode from a previous server process may still be loaded — especially if the old server wasn't fully killed before restarting.

**Fix:**

```powershell
# Step 1: Kill ALL Python processes
Get-Process python -ErrorAction SilentlyContinue | Stop-Process -Force

# Step 2: Purge ALL __pycache__ directories
Get-ChildItem -Recurse -Filter "__pycache__" -Directory -Force | Remove-Item -Recurse -Force

# Step 3: Purge loose .pyc files in agents/tools/ui
Get-ChildItem -Recurse -Filter "*.pyc" -File -Force -Path ".\agents","tools","ui" | Remove-Item -Force

# Step 4: Restart with bytecode verification disabled
python -B codex.py web      # -B flag = don't write .pyc files
```

**Verification:** After restart, check the server console for correct tool counts:
```
[STARTUP] Available engines: ['copilot', 'codex', 'grok', 'claude']
```
Claude should show **42 tools** (not 86), Grok should show **42 tools** (not 86).

### Flask Port Already in Use

```powershell
# Find the process using port 5050
netstat -ano | findstr ":5050"
# Kill it by PID
taskkill /F /PID <PID>
```

### API Key Not Found

Ensure `LLMs/.env` exists and contains:
```ini
DEEPSEEK_API_KEY=sk-your-actual-key-here
DEEPSEEK_MODEL=deepseek-v4-flash
```

---

## 📜 License

Licensed under the [Apache License 2.0](LICENSE), supplemented by the **Human Continuity Supplemental AI Safety License (HCASL) v0.2** — see [HCASL_License_v0.2.txt](HCASL_License_v0.2.txt).

**HCASL conditions all AI-related use of this software.** No Operator may use it to design, deploy, or operate an AI System whose intended purpose or reasonably foreseeable consequence is:

- the extermination or extinction of the human species,
- the permanent destruction of human civilization,
- the deliberate reduction of the global living human population below one thousand (1,000) individuals.

Lawful defensive actions to prevent imminent harm remain permitted, provided they prioritize de-escalation, containment, and preservation of human life. Any rights granted under the accompanying license automatically terminate upon a material violation of the Supplement (§8).
