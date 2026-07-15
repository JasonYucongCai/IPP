# ⚡ Codex Local

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11+-blue?logo=python" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/AI-DeepSeek%20V4-brightgreen?logo=openai" alt="DeepSeek V4">
  <img src="https://img.shields.io/badge/UI-Flask%20%2B%20CLI-orange?logo=flask" alt="Flask + CLI">
  <img src="https://img.shields.io/badge/License-Apache%202.0-lightgrey" alt="License">
</p>

> **A local AI coding agent powered by DeepSeek V4** — runs entirely on your machine with a web UI and terminal CLI.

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
- **LLMs/** — pluggable provider backends (DeepSeek, OpenAI, etc.)
- **agents/** — engine registry with dynamic discovery
- **tools/** — unified tool registry (45+ tools from Codex + Copilot)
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

## 📖 Table of Contents

- [Conceptual Foundation](#-conceptual-foundation-information-processing-procedure-ipp)
- [Project Structure](#project-structure)
- [IPP Module Ecosystem](#ipp-module-ecosystem)
- [Quick Start](#quick-start)
- [Configuration](#configuration)
- [Usage](#usage)
- [Architecture](#architecture)
- [Tools (Agent Capabilities)](#tools-agent-capabilities)

---

## Project Structure

```
codex.py              Main entry point — run this file!
config.py             Centralized configuration (loads LLMs/.env)
requirements.txt      Python dependencies

agents/               Agent architectures
  codex/              Codex agent — engine, system prompt, context mgmt

tools/                Tool implementations
  codex/              19-tool suite (definitions + implementations + dispatch)

LLMs/                 LLM provider backends
  deepseek/           DeepSeek V4 provider (OpenAI-compatible SDK)
  .env                API keys and configuration (kept here for security)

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

documentation/        Notebooks, proxy files, archives (reference only)
```

---

## Quick Start

### Prerequisites
- **Python 3.11+**
- **DeepSeek API key** ([get one here](https://platform.deepseek.com/api_keys))

### 1. Navigate to Project

```powershell
cd "d:\Deepin\Programming\20260712 Codex"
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
| `DEEPSEEK_MODEL` | `deepseek-v4-flash` | Model: `deepseek-v4-pro` or `deepseek-v4-flash` |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | API endpoint |
| `DEEPSEEK_THINKING` | *(empty)* | Reasoning mode: `"medium"` or `"high"` (Pro only) |
| `PUSHOVER_USER` | *(optional)* | Pushover user key |
| `PUSHOVER_TOKEN` | *(optional)* | Pushover app token |
| `MAX_TOKENS` | `4096` | Max response tokens (up to 384K for V4) |
| `TEMPERATURE` | `0.3` | 0.0–2.0; lower = more deterministic |
| `CODEX_CONDA_ENV` | *(empty)* | Active conda environment for shell commands |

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
│                     UNIFIED API LAYER                                │
│  (agents/api.py · tools/api.py · mcp/api.py · kg/api.py · ref/api) │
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

The agent has **45+ tools** across **13 categories** (Codex 19 + Copilot 26), unified in a single ToolRegistry:

| Category | Tools | Count |
|---|---|---|
| 📁 File I/O | `read_file`, `write_file`, `list_directory`, `apply_patch` | 4 |
| 🔍 Search | `search_files`, `grep_search`, `find_text`, `github_search` | 4+ |
| 💻 System | `shell_command`, `run_in_terminal` | 2 |
| 🖼️ Media | `view_image` | 1 |
| 🕐 Utility | `current_time`, `tool_search`, `session_store` | 3+ |
| 📋 Planning | `plan`, `manage_todo`, `task_complete` | 3+ |
| 👤 Interaction | `request_user_input` | 1 |
| 🤖 Multi-Agent | `spawn_agent`, `wait_agent`, `list_agents`, `cancel_agent`, `explore_subagent` | 5+ |
| 📲 Push | `send_notification` | 1 |
| 🧠 Memory | `memory_read`, `memory_write` | 2 |
| 🌐 Web | `web_search`, `fetch_webpage` | 2 |
| 🧩 MCP | Dynamic (connected via MCP client) | ∞ |
| 🪄 Edit | `insert_edit`, `multi_replace`, `edit_notebook`, `edit_file` | 4+ |

All tools are defined in `tools/api.py` (unified registry) with JSON Schema definitions + Python implementations. External tool servers connect via MCP (`mcp/`) and register dynamically.

### New IPP Modules

| Module | Protocol | Description |
|---|---|---|
| `knowledge_graph/` | KGP | Decentralized knowledge graph — add nodes/edges, traverse, query, persist |
| `reference/` | RP | ArXiv paper search, download, dataset management, BibTeX export |

---

## Comparison: Codex Local vs OpenAI Codex CLI

| | Codex Local | OpenAI Codex CLI |
|---|---|---|
| **Language** | Python | Rust |
| **AI Backend** | DeepSeek V4 (your own key) | OpenAI (ChatGPT plan) |
| **Interface** | CLI + Web UI | Terminal only |
| **Scheduled Tasks** | ✅ Built-in | ❌ |
| **Projects & Tasks** | ✅ Built-in | ❌ |
| **LLM Provider** | Pluggable (LLMs/ package) | Hard-coded |
| **MCP Support** | ✅ JSON-RPC client | ✅ |
| **Knowledge Graph** | ✅ KGP (nodes, edges, traversal) | ❌ |
| **Reference DB** | ✅ RP (ArXiv search, papers, BibTeX) | ❌ |
| **IPP Architecture** | ✅ Unified IPP framework | ❌ |
| **License** | Apache 2.0 | Apache 2.0 |
| **API Cost** | Pay-per-token (DeepSeek) | Subscription fee |
