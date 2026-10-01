# agents/codex/ — Codex Agent Engine (Python port of the Rust workflow control loop)

## Purpose

`agents/codex/` is the IPP node that realizes the Codex CLI agent. Its workflow
control loop is a **faithful port of `codex-main/codex-rs/core/src/session/turn.rs`**
and friends — not a re-implementation. The engine facade (`engine.py`) keeps the
original public surface so the web UI, CLI, `agents.acp` and the IPP executor
work unchanged.

## Rust → Python mapping

| Rust (codex-rs)                              | Python (this folder)        |
|----------------------------------------------|-----------------------------|
| `protocol/src/protocol.rs` (`EventMsg`, `AgentStatus`, `ReviewDecision`, `TurnAbortReason`, `AskForApproval`) | `events.py`, `policy.py` |
| `core/src/agent/status.rs` (`agent_status_from_event`, `is_final`) | `events.py` |
| `core/src/session/turn.rs` `run_turn`        | `turn.py` `run_turn`        |
| `core/src/session/turn.rs` `run_sampling_request` | `turn.py` `run_sampling_request` |
| `core/src/session/turn.rs` `try_run_sampling_request` | `turn.py` `try_run_sampling_request` |
| `core/src/session/input_queue.rs`            | `input_queue.py`            |
| `core/src/session/session.rs` / `codex_thread.rs` | `session.py`           |
| `core/src/session/turn_context.rs` / `step_context.rs` | `context.py`         |
| `core/src/tools/sandboxing.rs` (`ApprovalStore`, `with_cached_approval`, `default_exec_approval_requirement`) | `approvals.py`, `policy.py` |
| `core/src/tools/router.rs` / `stream_events_utils.rs` | `router.py`          |
| `core/src/compact.rs` / `compact_token_budget.rs` / `token_budget.rs` | `compact.py`, `budget.py` |
| `core/src/hook_runtime.rs`                   | `hooks.py`                  |
| `core/src/turn_diff_tracker.rs`              | `diff_tracker.py`           |
| `core/src/session/world_state.rs`            | `world_state.py`            |
| `core/src/agents_md_manager.rs`              | `context.py` `load_project_docs` |
| `core/src/features.rs`                       | `context.py` `FeatureFlags` |

## Workflow control loop (what `run_turn` does — port of session/turn.rs)

1. **Pre-sampling compaction** — estimates pending incoming items and compacts
   preemptively (PreTurn phase).
2. **Step context + world state** — one request view per sampling request;
   records the reference context for mid-turn re-injection.
3. **Skills/plugins injection** — the Python toolset is flat (`tools.codex`);
   no skills crate (documented port boundary).
4. **Session-start hooks** → **input hooks + record input**.
5. **Main loop**:
   - drain pending steering (`InputQueue`) *between* sampling requests —
     fresh turn input is sampled first (`can_drain_pending_input = not input`);
   - build the sampling input from history; `run_sampling_request` with the
     retry loop (`stream_max_retries`, backoff, rate-limit updates);
   - post-sampling: `needs_follow_up = model_needs_follow_up or has_pending_input`;
     auto-compaction (MidTurn, ContextLimit, world state re-injected
     BeforeLastUserMessage) when `needs_follow_up && (new context window ||
     token limit reached)`;
   - stop hooks (block-with-continuation or stop); error arms: TurnAborted,
     invalid-image sanitization, context-window / usage-limit, general.
6. Turn completion → `TurnComplete(last_agent_message)` → status `Completed`.

The streaming state machine (`try_run_sampling_request`) mirrors the Rust
receive loop: text/thinking deltas stream to the UI, tool calls are queued
and executed in order (optional FuturesOrdered-style parallelism via
`parallel_tool_calls=True`), usage events are emitted, and a stream closed
before `response.completed` is a retryable error.

## Approval & sandbox policy (port of tools/sandboxing.rs)

`AskForApproval`: `never` / `on_request` (default) / `granular` / `untrusted`.
`default_exec_approval_requirement(policy, fs_policy)` is the exact port of
the Rust decision table. Session-scoped grants cache (`ApprovalStore` +
`with_cached_approval`) — approve-for-session stores the decision per key.
Interactive prompting goes through the engine's `approval_handler`
callback (blocking); without a handler, restricted-mode calls are denied
headlessly (never hang).

Default profile: `FullTrust` (unrestricted filesystem) → tools run without
prompts, preserving the original UI behavior. `ReadOnly` profile switches
the sandbox policy to restricted → shell/file tools require approval.

## Control surface (CodexThread port)

```python
from agents.codex import CodexEngine

engine = CodexEngine(model="deepseek-v4-flash")   # IPPProvider under the hood
engine.chat("Create a hello.py file")             # final text
engine.chat_stream("Create a hello.py file")      # ToolCallEvent stream
engine.steer("use a class instead")               # steering drained mid-turn
engine.abort()                                    # interrupt → status Interrupted
engine.status                                     # AgentStatus
engine.compact()                                  # manual compaction
engine.reset()
engine.load_mcp_server("fs", command="npx -y @modelcontextprotocol/server-filesystem")
```

## Event contract (UI stream)

`start, text, thinking, tool_call, tool_result, done, error, compaction,
usage, approval, reminder, turn_diff, aborted` — all JSON-safe via
`ToolCallEvent.to_dict()`.

## Tool Count: 19

All tools live in `tools/codex/tools.py` (`shell_command`, `read_file`,
`write_file`, `list_directory`, `search_files`, `grep_search`, `apply_patch`,
`view_image`, `current_time`, `plan`, `request_user_input`, `spawn_agent`,
`wait_agent`, `list_agents`, `cancel_agent`, `send_notification`,
`memory_read`, `memory_write`, `web_search`). Tool execution is routed
through the `tools.codex` IPP node (guardrail envelope, Invariant I2).
