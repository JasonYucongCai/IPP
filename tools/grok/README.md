# tools/grok/ — Grok-Specific Tools (SpaceXAI grok-build Port)

Ported from `xai-grok-tools` Rust crate. 17 tools across 8 categories.
Uses shared `tools/web_utils.py` for web fetching with JS-skeleton detection
and RSS fallback.

## Tool Catalog

### Plan Mode Tools (`plan_tools.py`)
| Tool | Description |
|------|-------------|
| `enter_plan_mode` | Create a structured plan with steps, dependencies, risk areas, and rollback plan. Must be approved before execution. |
| `exit_plan_mode` | Exit planning mode with user approval. Applies feedback/modifications then switches to execution. |
| `get_plan_status` | Read current plan state — steps, approval status, completion. |

### Question Tools (`question_tools.py`)
| Tool | Description |
|------|-------------|
| `ask_user_question` | Structured multi-choice questions with recommended options, multi-select, and freeform input support. |

### Goal Tools (`goal_tools.py`)
| Tool | Description |
|------|-------------|
| `update_goal` | Create or update a structured goal with token budgets, verification stages, completion criteria, and continuation directives. |
| `get_goal_status` | Query goal state, progress, budgets, and verification status. |

### Scheduler Tools (`scheduler_tools.py`)
| Tool | Description |
|------|-------------|
| `scheduler_create` | Schedule a recurring agent turn (interval, hourly, daily, weekly, or cron). |
| `scheduler_delete` | Remove a scheduled turn by name. |
| `scheduler_list` | List all scheduled tasks with status. |

### Monitor Tools (`monitor_tools.py`)
| Tool | Description |
|------|-------------|
| `monitor_start` | Start watching a file or process for changes/completion. |
| `monitor_check` | Check current status of a monitor. |
| `monitor_stop` | Stop an active monitor. |

### Media Tools (`media_tools.py`)
| Tool | Description |
|------|-------------|
| `image_gen` | Generate an image from a text description (requires API key). |
| `image_edit` | Edit an existing image based on text instructions. |
| `deploy_app` | Deploy an application to a hosting service (Vercel, Netlify, etc.). |

### Web Tools (`web_fetch_tool.py`)
| Tool | Description |
|------|-------------|
| `web_fetch` | Fetch content from a URL with SSRF protection, curl browser emulation, JS-skeleton detection, automatic RSS fallback for 40+ JS-heavy news sites, and HTML-to-text extraction. Uses shared `tools/web_utils.py`. |

### LSP Tools (`lsp_tool.py`)
| Tool | Description |
|------|-------------|
| `lsp` | LSP-based code navigation: go-to-definition, find-references, hover info, document symbols. |

## JS-Skeleton Detection & RSS Fallback

The `web_fetch` tool uses `tools/web_utils.py` which provides:

- **JS-Skeleton Detection**: Heuristic to detect React/Vue/Next.js rendered pages (text ratio < 5% + framework markers)
- **URL Rewriting**: Maps 40+ JS-heavy sites to RSS or text-mode alternatives (text.npr.org, lite.cnn.com)
- **RSS Fallback**: Automatically fetches Google News RSS headlines for sites like apnews.com, reuters.com, bbc.com

## Registration

All tools are registered into the global `ToolRegistry` via `register_all_grok_tools()`,
which is called automatically at startup by `tools/api.py`.
