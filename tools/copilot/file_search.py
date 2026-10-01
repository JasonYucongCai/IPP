# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/copilot/file_search.py — FileSearch / CodebaseSearch tools

Port-lite of grok-build xai-fuzzy-file-search + xai-codebase-graph and
VS Code's codebase search:

  file_search      — fuzzy filename discovery (nucleo-style scoring
                     without the Rust dependency: substring + subsequence
                     scoring over a cached workspace file index)
  codebase_search  — codebase-graph search (symbol/definition/reference
                     search port-lite: ripgrep-class queries + Python
                     AST/plain-text symbol extraction)
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Optional

from tools.copilot.tool_base import BaseTool, ToolContext, ToolResult

logger = logging.getLogger("codex.tools.file_search")

EXCLUDED_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__",
                 ".ipp_audit", "dist", "build", "site-packages",
                 "vscode-main", "codex-main", "claude-code-main",
                 "grok-build-main"}
MAX_INDEX_FILES = 20_000
MAX_RESULTS = 40


# ══════════════════════════════════════════════════════════════════════════════
# Workspace file index — one cached walk per workspace root
# ══════════════════════════════════════════════════════════════════════════════

class _FileIndex:
    """Cached file index with fuzzy scoring (subsequence + substring)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._cache: dict = {}      # root → (mtime, [relative paths])

    def files_for(self, root: str) -> list:
        root = str(root)
        with self._lock:
            entry = self._cache.get(root)
            if entry is not None:
                mtime, files = entry
                try:
                    if os.path.getmtime(root) <= mtime:
                        return files
                except OSError:
                    return files
        files = self._walk(root)
        with self._lock:
            self._cache[root] = (time.time(), files)
        return files

    @staticmethod
    def _walk(root: str) -> list:
        results: list = []
        base = Path(root)
        try:
            for current, dirs, names in os.walk(root):
                dirs[:] = [d for d in dirs if d not in EXCLUDED_DIRS
                           and not d.endswith("-main")]
                for name in names:
                    rel = str(Path(current) / name)[len(str(base)) + 1:]
                    results.append(rel.replace(os.sep, "/"))
                    if len(results) >= MAX_INDEX_FILES:
                        return results
        except OSError:
            pass
        return results


_index = _FileIndex()


def fuzzy_score(path: str, query: str) -> float:
    """Score a path against a query (higher = better).

    Exact substring matches score highest; otherwise subsequence
    matching with adjacency bonuses (nucleo-style port-lite).
    """
    path_l = path.lower()
    query_l = query.lower()
    if not query_l:
        return 0.0
    if path_l == query_l:
        return 1000.0
    if path_l.endswith("/" + query_l) or path_l == Path(query_l).name.lower():
        return 900.0
    if query_l in path_l:
        pos = path_l.find(query_l)
        return 500.0 + 200.0 / (1 + pos)
    # subsequence match
    score = 0.0
    qi = 0
    last_pos = -2
    for i, ch in enumerate(path_l):
        if qi < len(query_l) and ch == query_l[qi]:
            if i == last_pos + 1:
                score += 2.0
            else:
                score += 1.0
            last_pos = i
            qi += 1
    if qi != len(query_l):
        return 0.0
    return score


def search_files_fuzzy(root: str, query: str, max_results: int = MAX_RESULTS) -> list:
    files = _index.files_for(root)
    scored = [(fuzzy_score(f, query), f) for f in files]
    scored = [(s, f) for s, f in scored if s > 0]
    scored.sort(key=lambda item: -item[0])
    return [f for _, f in scored[:max_results]]


# ══════════════════════════════════════════════════════════════════════════════
# FileSearchTool — file_search
# ══════════════════════════════════════════════════════════════════════════════

class FileSearchTool(BaseTool):
    """Fuzzy filename search over the workspace (xai-fuzzy-file-search)."""

    tool_name = "file_search"
    display_name = "File Search"
    tool_reference_name = "fileSearch"
    deferred = True

    tool_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string",
                      "description": "Filename or path fragment to search for "
                                     "(fuzzy matched)."},
            "max_results": {"type": "integer", "minimum": 1, "maximum": 100,
                            "description": "Maximum results to return. "
                                           "Default 40."},
        },
        "required": ["query"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        query = str(args.get("query", "")).strip()
        if not query:
            return ToolResult.fail("'query' is required")
        root = ctx.workspace_root or os.getcwd()
        max_results = int(args.get("max_results", MAX_RESULTS))
        matches = search_files_fuzzy(root, query, max_results)
        if not matches:
            return ToolResult.ok(
                content=f"No files matching '{query}'.",
                metadata={"query": query, "count": 0})
        body = "\n".join(matches)
        return ToolResult.ok(
            content=f"{len(matches)} file(s) matching '{query}':\n{body}",
            metadata={"query": query, "count": len(matches)})


# ══════════════════════════════════════════════════════════════════════════════
# CodebaseSearchTool — codebase_search
# ══════════════════════════════════════════════════════════════════════════════

_SYMBOL_RE = re.compile(
    r"^(class|def|async def|fn|function|struct|enum|interface|type|"
    r"const|let|var|public|export)\s+([A-Za-z_][A-Za-z0-9_]*)", re.MULTILINE)


def _grep_tree(root: str, pattern: str, max_hits: int) -> list:
    """Regex search over workspace text files (ripgrep-class port)."""
    hits: list = []
    try:
        compiled = re.compile(pattern)
    except re.error:
        return hits
    base = Path(root)
    for current, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in EXCLUDED_DIRS
                   and not d.endswith("-main")]
        for name in names:
            if not _is_text_name(name):
                continue
            path = Path(current) / name
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            rel = str(path)[len(str(base)) + 1:]
            for m in compiled.finditer(text):
                line_no = text.count("\n", 0, m.start()) + 1
                line = text.splitlines()[line_no - 1].strip()[:160]
                hits.append(f"{rel}:{line_no}: {line}")
                if len(hits) >= max_hits:
                    return hits
    return hits


def _is_text_name(name: str) -> bool:
    ext = Path(name).suffix.lower()
    if ext in {".py", ".js", ".ts", ".tsx", ".jsx", ".rs", ".go", ".java",
               ".c", ".h", ".cpp", ".hpp", ".cs", ".rb", ".php", ".swift",
               ".kt", ".scala", ".sh", ".ps1", ".md", ".txt", ".json",
               ".toml", ".yaml", ".yml", ".css", ".html", ".sql"}:
        return True
    return ext == "" or ext.startswith(".")


class CodebaseSearchTool(BaseTool):
    """Codebase-graph search (xai-codebase-graph port-lite).

    Searches symbol definitions and references across the workspace —
    regex over text plus Python/JS-style symbol extraction.
    """

    tool_name = "codebase_search"
    display_name = "Codebase Search"
    tool_reference_name = "codebaseSearch"
    deferred = True

    tool_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string",
                      "description": "Symbol name, definition text, or regex "
                                     "to search for."},
            "search_type": {"type": "string",
                            "enum": ["symbol", "regex", "references"],
                            "description": "symbol = definition lines; "
                                           "regex = raw regex; references = "
                                           "all usages. Default: symbol."},
            "max_results": {"type": "integer", "minimum": 1, "maximum": 100,
                            "description": "Maximum hits. Default 40."},
        },
        "required": ["query"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        query = str(args.get("query", "")).strip()
        if not query:
            return ToolResult.fail("'query' is required")
        root = ctx.workspace_root or os.getcwd()
        max_results = int(args.get("max_results", MAX_RESULTS))
        search_type = str(args.get("search_type", "symbol"))

        if search_type == "regex":
            pattern = query
        elif search_type == "references":
            pattern = re.escape(query)
        else:  # symbol
            pattern = (r"^(class|def|async def|fn|function|struct|enum|"
                       r"interface|type|const|let|var|public|export)\s+"
                       + re.escape(query) + r"\b")

        hits = _grep_tree(root, pattern, max_results)
        if not hits:
            return ToolResult.ok(
                content=f"No matches for '{query}' "
                        f"({search_type} search).",
                metadata={"query": query, "search_type": search_type,
                          "count": 0})
        body = "\n".join(hits)
        return ToolResult.ok(
            content=f"{len(hits)} match(es) for '{query}' "
                    f"({search_type}):\n{body}",
            metadata={"query": query, "search_type": search_type,
                      "count": len(hits)})
