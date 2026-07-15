"""tools/copilot/web_tools.py — Web, GitHub, & Fetch tools (4 tools)

Copilot equivalents: fetch_webpage, github_repo, github_text_search, tool_search
"""
from __future__ import annotations
from typing import Any
from .tool_base import WebTool, ReadOnlyTool, ToolContext, ToolResult


class FetchWebpageTool(WebTool):
    tool_name = "fetch_webpage"
    tool_reference_name = "fetch"
    display_name = "Fetch Webpage"
    deferred = True
    tool_schema = {
        "type": "object", "required": ["urls", "query"],
        "properties": {
            "urls": {"type": "array", "items": {"type": "string"}, "description": "URLs to fetch."},
            "query": {"type": "string", "description": "What to find in the page."},
        },
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        urls = args.get("urls", [])
        query = args.get("query", "")
        results = []
        for url in urls[:3]:
            try:
                import urllib.request, re
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=15) as r:
                    text = r.read().decode("utf-8", errors="replace")[:5000]
                results.append(f"--- {url} ---\n{text[:800]}")
            except Exception as e:
                results.append(f"--- {url} ---\nError: {e}")
        return ToolResult.ok(content="\n\n".join(results) or f"No content from {urls}")


class GithubRepoTool(WebTool):
    tool_name = "github_repo"
    tool_reference_name = "githubRepo"
    display_name = "GitHub Repo Search"
    deferred = True
    tool_schema = {
        "type": "object", "required": ["repo", "query"],
        "properties": {
            "repo": {"type": "string", "description": "Repository name: owner/repo."},
            "query": {"type": "string", "description": "What to search for in the repo."},
        },
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=f"GitHub repo search: {args.get('query','')} in {args.get('repo','')}\n(requires GitHub API token for full functionality)")


class GithubTextSearchTool(WebTool):
    tool_name = "github_text_search"
    tool_reference_name = "githubTextSearch"
    display_name = "GitHub Text Search"
    deferred = True
    tool_schema = {
        "type": "object", "required": ["scope", "query"],
        "properties": {
            "scope": {"type": "string", "description": "owner/repo or org name."},
            "query": {"type": "string", "description": "Text/regex to search for."},
            "maxResults": {"type": "number", "description": "Max results. Default 100."},
        },
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult.ok(content=f"GitHub text search: {args.get('query','')} in {args.get('scope','')}\n(requires GitHub API token for full functionality)")


class ToolSearchTool(ReadOnlyTool):
    tool_name = "tool_search"
    tool_reference_name = "toolSearch"
    display_name = "Tool Search"
    deferred = True
    tags = ["utility"]
    tool_schema = {
        "type": "object", "properties": {
            "query": {"type": "string", "description": "What tool to search for."},
        },
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        from tools.copilot.tool_registry import get_tool_registry
        reg = get_tool_registry()
        query = (args.get("query", "")).lower()
        matches = []
        for t in reg.get_summary().get("tools", []):
            name = t["name"]
            if query in name.lower() or query in t.get("display", "").lower():
                matches.append(f"  {name} ({t.get('display', name)})")
        if not matches:
            return ToolResult.ok(content=f"No tools matching {query!r}. Use '*' to list all. Total: {reg.tool_count}")
        return ToolResult.ok(content=f"Tools matching {query!r}:\n" + "\n".join(matches[:20]))
