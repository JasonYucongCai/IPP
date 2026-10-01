# agents/grok/ — Grok Agent Engine (SpaceXAI grok-build Port)

## Purpose

A comprehensive Python port of SpaceXAI's `grok` CLI/TUI agent runtime from
[grok-build](https://github.com/XAI/grok-build) (analyzed 2026-08-28), fully
integrated into the IPP ACP/MCP dispatch layer alongside Copilot, Codex, and
Claude engines.

## Rust → Python mapping

| grok-build-main (Rust)                        | This folder (Python)        |
|-----------------------------------------------|-----------------------------|
| `xai-grok-shell/src/session/turn.rs` (loop)   | `engine.py` `chat_stream`   |
| `xai-chat-state/` (prompt_index, snapshot/restore, RepairHistory, PruneOldToolResults) | `chat_state.py` |
| `xai-interjection-core/` (buffer + `<user_query>` framing, 25K truncation) | `interjections.py` |
| `xai-agent-lifecycle/` `InputPolicy` + `xai-message-delivery-core` | `input_policy.py` |
| `xai-grok-session-events/` (events.jsonl)     | `session_events.py`         |
| `xai-grok-sampler/` + `sampler_turn.rs` (TransientRetryState 3/step 10/prompt, backoff [2s,10s,30s]) + `doom_loop.rs` | `sampling.py` |
| `xai-tool-runtime/` (ToolStream, notifications, 40K/20K output caps, `lock_path_for_args`) | `tool_runtime.py` |
| `xai-circuit-breaker/`                        | `circuit_breaker.py`        |
| `xai-grok-compaction/code_compaction` (full-replace) + `xai-compaction-transcript` (segments) | `compaction_full.py` |
| `xai-grok-memory/` (MEMORY.md files)          | `memory_files.py`           |
| `xai-hunk-tracker/`                           | `hunk_tracker.py`           |
| session persistence (`chat_history.jsonl`, `summary.json`, resume) + `xai-grok-active-sessions` | `session_persistence.py` |
| `xai-token-estimation/` (bytes/4, 85% gate)   | `token_estimation.py`       |

## The turn flow (what chat_stream does)

1. **Prompt gate** — `UserPromptSubmit` hooks (JSON on stdin, exit 2 =
   block) may refuse the prompt before persistence
2. **Turn start** — session event + `prompt_index` boundary; system prompt
   + `<memory-context>` injection from `~/.grok/memory/`
3. **Loop** — interjection drain (steer without cancel) → sampling with
   bounded transient retries + circuit breaker → doom-loop detection
   (exact-repetition signal, recovery `<system-reminder>`) → tool batch:
   permission check → PreToolUse hook gate (Allow/Ask/Deny/Defer) →
   same-file calls serialized behind per-path locks, the rest concurrent →
   hunk tracking for edits
4. **Compaction** — at 85% of the context window: memory-flush turn →
   PreCompact hooks → full-replace summarization → PostCompact hooks →
   compacted segments archived to `compaction/segment_NNN.md` + `INDEX.md`
5. **Turn end** — Stop-gate hooks (block-and-continue), todo gate (≤2
   fires), completion requirement (`task_complete`), `events.jsonl` +
   `summary.json` persistence, active-session unregister

## Control surface

```python
from agents.grok import create_engine
engine = create_engine(preset="grok-build", autopilot=True)
engine.chat_stream("Build a REST API")
engine.steer("use a class instead")   # <user_query> interjection, no cancel
engine.abort()                        # fatal cancel at the next safe point
engine.get_diagnostics()              # all 25 subsystems incl. hunks,
                                      # doom loop, retries, memory, breaker
```

## Tests

`python tests/test_grok_workflow_loop.py` — 68 offline checks covering token
estimation, circuit breaker, input policy/delivery, interjections, chat state
(repair/prune/rewind), tool runtime (caps/same-file locks), sampling retries +
doom loop, session events, memory files, hunk tracker, persistence, full-
replace compaction, hook gates, and the engine loop (tools, steering, abort,
doom-loop recovery, completion requirement).
