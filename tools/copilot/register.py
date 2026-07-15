"""tools/copilot/register.py — Mega-Registry: ALL Codex+Copilot tools (~79 tools)"""
from __future__ import annotations
import logging
logger = logging.getLogger("codex.tools.register")
_REGISTERED = False

def register_all_tools() -> int:
    global _REGISTERED
    if _REGISTERED:
        from .tool_registry import get_tool_registry
        return get_tool_registry().tool_count

    from .tool_registry import get_tool_registry
    reg = get_tool_registry()

    # ═══════════════════════════════════════════════════════════════
    # PHASE 1 — Codex base tools (19)
    # ═══════════════════════════════════════════════════════════════
    from tools.codex.tool_classes import CODEX_TOOL_CLASSES
    reg.register_many([cls() for cls in CODEX_TOOL_CLASSES])
    logger.info(f"Codex: {len(CODEX_TOOL_CLASSES)} tools")

    # ═══════════════════════════════════════════════════════════════
    # PHASE 2 — Copilot Read tools (3)
    # ═══════════════════════════════════════════════════════════════
    from .read_file import ReadFileTool
    from .search_tools import ListDirectoryTool
    from .memory_tools import ViewImageTool
    reg.register_many([ReadFileTool(), ListDirectoryTool(), ViewImageTool()])

    # ═══════════════════════════════════════════════════════════════
    # PHASE 3 — Copilot Search tools (6)
    # ═══════════════════════════════════════════════════════════════
    from .search_tools import SearchFilesTool, GrepSearchTool
    from .vscode_tools import SearchWorkspaceSymbolsTool, FindTestFilesTool
    from .core_tools import GetChangedFilesTool, ReadProjectStructureTool
    reg.register_many([
        SearchFilesTool(), GrepSearchTool(),
        SearchWorkspaceSymbolsTool(), FindTestFilesTool(),
        GetChangedFilesTool(), ReadProjectStructureTool(),
    ])

    # ═══════════════════════════════════════════════════════════════
    # PHASE 4 — Copilot Edit tools (6)
    # ═══════════════════════════════════════════════════════════════
    from .write_file import WriteFileTool, CreateDirectoryTool
    from .replace_string import ReplaceStringTool, MultiReplaceStringTool
    from .core_tools import EditFileCoreTool
    reg.register_many([
        WriteFileTool(), CreateDirectoryTool(),
        ReplaceStringTool(), MultiReplaceStringTool(),
        EditFileCoreTool(),
    ])

    # ═══════════════════════════════════════════════════════════════
    # PHASE 5 — Copilot Execute tools (3)
    # ═══════════════════════════════════════════════════════════════
    from .shell_tools import ShellCommandTool
    from .sub_agent import ExecutionSubagentTool
    from .terminal_tools import RunInTerminalTool
    reg.register_many([ShellCommandTool(), ExecutionSubagentTool(), RunInTerminalTool()])

    # ═══════════════════════════════════════════════════════════════
    # PHASE 6 — Copilot Plan tools (4)
    # ═══════════════════════════════════════════════════════════════
    from .shell_tools import PlanTool, ManageTodoListTool, TaskCompleteTool
    from .memory_tools import RequestUserInputTool
    reg.register_many([PlanTool(), ManageTodoListTool(), TaskCompleteTool(), RequestUserInputTool()])

    # ═══════════════════════════════════════════════════════════════
    # PHASE 7 — Copilot Sub-Agent tools (7)
    # ═══════════════════════════════════════════════════════════════
    from .sub_agent import SearchSubagentTool, SpawnAgentTool, WaitAgentTool, ListAgentsTool, CancelAgentTool
    from .core_tools import ExploreSubagentTool
    from .vscode_tools import SwitchAgentTool
    reg.register_many([
        SearchSubagentTool(), ExploreSubagentTool(),
        SpawnAgentTool(), WaitAgentTool(), ListAgentsTool(), CancelAgentTool(),
        SwitchAgentTool(),
    ])

    # ═══════════════════════════════════════════════════════════════
    # PHASE 8 — Copilot Memory tools (4)
    # ═══════════════════════════════════════════════════════════════
    from .memory_tools import MemoryReadTool, MemoryWriteTool
    from .vscode_tools import ResolveMemoryFileUriTool, SessionStoreSqlTool
    reg.register_many([MemoryReadTool(), MemoryWriteTool(), ResolveMemoryFileUriTool(), SessionStoreSqlTool()])

    # ═══════════════════════════════════════════════════════════════
    # PHASE 9 — Copilot Web tools (4)
    # ═══════════════════════════════════════════════════════════════
    from .memory_tools import WebSearchTool
    from .web_tools import FetchWebpageTool, GithubRepoTool, GithubTextSearchTool
    reg.register_many([WebSearchTool(), FetchWebpageTool(), GithubRepoTool(), GithubTextSearchTool()])

    # ═══════════════════════════════════════════════════════════════
    # PHASE 10 — Copilot Utility tools (4)
    # ═══════════════════════════════════════════════════════════════
    from .memory_tools import CurrentTimeTool, GetErrorsTool, SendNotificationTool
    from .web_tools import ToolSearchTool
    reg.register_many([CurrentTimeTool(), GetErrorsTool(), SendNotificationTool(), ToolSearchTool()])

    # ═══════════════════════════════════════════════════════════════
    # PHASE 11 — Copilot Jupyter tools (5)
    # ═══════════════════════════════════════════════════════════════
    from .notebook_tools import (
        CreateJupyterNotebookTool, EditNotebookTool, RunNotebookCellTool,
        GetNotebookSummaryTool, ReadNotebookCellOutputTool,
    )
    reg.register_many([
        CreateJupyterNotebookTool(), EditNotebookTool(), RunNotebookCellTool(),
        GetNotebookSummaryTool(), ReadNotebookCellOutputTool(),
    ])

    # ═══════════════════════════════════════════════════════════════
    # PHASE 12 — Copilot Terminal tools (6 more)
    # ═══════════════════════════════════════════════════════════════
    from .terminal_tools import (
        GetTerminalOutputTool, SendToTerminalTool, KillTerminalTool,
        TerminalSelectionTool, TerminalLastCommandTool,
        CreateAndRunTaskTool, GetTaskOutputTool,
    )
    reg.register_many([
        GetTerminalOutputTool(), SendToTerminalTool(), KillTerminalTool(),
        TerminalSelectionTool(), TerminalLastCommandTool(),
        CreateAndRunTaskTool(), GetTaskOutputTool(),
    ])

    # ═══════════════════════════════════════════════════════════════
    # PHASE 13 — Copilot VS Code tools (4 more)
    # ═══════════════════════════════════════════════════════════════
    from .vscode_tools import GetVSCodeAPITool, InstallExtensionTool, RunVSCodeCommandTool, CreateNewWorkspaceTool
    reg.register_many([GetVSCodeAPITool(), InstallExtensionTool(), RunVSCodeCommandTool(), CreateNewWorkspaceTool()])

    # ═══════════════════════════════════════════════════════════════
    # PHASE 14 — Copilot Core tools (7)
    # ═══════════════════════════════════════════════════════════════
    from .core_tools import (
        AskQuestionsTool, ConfirmationTool, ReviewPlanTool,
        SetArtifactRulesTool, SetArtifactsTool, TestFailureTool,
    )
    reg.register_many([
        AskQuestionsTool(), ConfirmationTool(), ReviewPlanTool(),
        SetArtifactRulesTool(), SetArtifactsTool(), TestFailureTool(),
    ])

    _REGISTERED = True
    total = reg.tool_count
    logger.info(f"MEGA-REGISTRY: {total} tools across Codex + Copilot")
    return total


def is_registered() -> bool:
    return _REGISTERED
