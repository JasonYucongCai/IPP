# agents/copilot/ — Copilot Agent (VS Code chat integration port)

## Purpose

The platform's **default engine** — now a faithful port of how GitHub Copilot
chat is integrated into VS Code, mapped from `vscode-main/src/vs/workbench/
contrib/chat/` (analyzed 2026-08-28):

| vscode-main (TS)                                          | This folder (Python)      |
|-----------------------------------------------------------|---------------------------|
| `common/chatService/chatService.ts` + `chatServiceImpl`   | `engine.py` (request flow), `protocol.py` (request/response models, invocation state machine) |
| `common/languageModels.ts` (parts protocol)               | `protocol.py` (`ChatMessage`, text/thinking/tool_use/tool_result parts, OpenAI flattening) |
| `common/requestParser/`                                   | `request_parser.py` (`@agent` `/command` `#tool`) |
| `common/participants/chatAgents.ts`                       | `agents.py` (`ChatAgentService`, locations, default agent) |
| `common/tools/languageModelToolsService.ts`               | `tools_service.py` (`ToolData`, `ToolSet`, per-model filtering, `invokeTool`) |
| `common/tools/languageModelToolsConfirmationService.ts`   | `confirmation_service.py` (combination keys, session grants) |
| `common/tools/builtinTools/`                              | `builtin_tools.py` (todo list, task_complete, askQuestions, reviewPlan, runSubagent, confirmations) |
| `common/editing/chatEditingService.ts`                    | `edit_session.py` (snapshots, streaming edits, Keep/Undo, diffs) |
| `common/promptSyntax/` (`.instructions.md`/skills)        | `prompt_files.py` (frontmatter, automatic instructions with keyword-matched skills) |
| `common/chatModes.ts` + permission levels                 | `modes.py` (`ChatModeKind`, `ChatPermissionLevel` AutoApprove/Autopilot) |
| `common/chatSelectedModel.ts`                             | `model_selection.py` (`chat.currentLanguageModel.{location}`) |

## The request flow (what chat_stream does)

1. **Parse** — `@agent` / `/command` / `#tool` tokens; unknown agents error
2. **Request model** — `ChatRequestModel` + `ChatResponseModel` per turn
3. **Context** — system prompt + automatic instructions (`.instructions.md`
   + keyword-matched `SKILL.md`, vendored trees excluded, size-capped)
4. **Tool invocations** — every tool call runs the VS Code state machine:
   `Streaming → WaitingForConfirmation → Executing → Completed`, with
   `ConfirmationMessages`, session-scoped grants, and permission levels
   (`Default` / `AutoApprove` / `Autopilot`). Headless = deny, never hang.
5. **Edits** — edit tools snapshot files before execution and register
   `ModifiedFileEntry`s in the `ChatEditingSession` (Keep/Undo per file,
   unified diffs per request)
6. **Built-in cards** — `todo`, `plan_review`, `elicitation`, `confirmation`
   events carry `IChatTodoListContent` / `IChatPlanReview` / elicitation
   state to the UI

## Control surface

```python
from agents.copilot import CodexEngine
engine = CodexEngine(permission_level="autoApprove")  # or autopilot=True
engine.chat_stream("Build a REST API")
engine.steer("use a class instead")   # drained between rounds (Steering queue)
engine.abort()                        # interrupt the turn
engine.confirm_tool(call_id, approve=True, remember_session=True)
engine.run_subagent("explore", "map the call graph", depth=1)
engine.builtin_state.snapshot()       # todos / plan / elicitications
engine.edit_session.get_diff_for_session()
```

## Tests

`python tests/test_copilot_workflow_loop.py` — 56 offline checks covering the
parser, parts protocol, modes/permission, agent service, tools service
(per-model filtering, confirmation gate, auto-approve), confirmation grants,
built-in tools, edit session, prompt files, the engine loop, and
steer/abort. All suites: 475 platform + 61 codex + 52 claude + 56 copilot.
