# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/grok/web_fetch_tool.py — WebFetchTool with JS-Skeleton Detection & RSS Fallback

Ported from Rust: xai-grok-tools + enhanced with IPP web_utils.

Features:
  - SSRF protection (blocks internal IPs, private networks, localhost)
  - curl for browser-like fetching (Chrome UA, follows redirects)
  - JS-skeleton detection — automatically falls back to RSS for JS-heavy sites
  - URL rewriting for known text-mode alternatives (text.npr.org, lite.cnn.com)
  - Robust HTML-to-text extraction
  - Content size limits + truncation reporting
"""

from __future__ import annotations

import re
from typing import Any

from tools.copilot.tool_base import BaseTool, ToolContext, ToolResult
from tools.web_utils import (
    is_ssrf_safe, fetch_with_curl, html_to_text,
    is_js_skeleton, rewrite_url, get_rss_description,
)

# ── Local config ──────────────────────────────────────────────────────
MAX_CONTENT_LENGTH = 5 * 1024 * 1024


# ══════════════════════════════════════════════════════════════════════════════
# WebFetchTool — with JS-skeleton detection and RSS fallback
# ══════════════════════════════════════════════════════════════════════════════

class WebFetchTool(BaseTool):
    """Fetch content from a web URL with SSRF protection, JS-skeleton detection,
    and automatic RSS fallback for JavaScript-heavy sites.

    Features:
      - curl for browser-like fetching (Chrome UA)
      - JS-skeleton detection — falls back to RSS for React/Vue/Next.js sites
      - URL rewriting for text-mode alternatives (text.npr.org, lite.cnn.com)
      - SSRF protection
    """

    tool_name = "web_fetch"
    display_name = "Web Fetch"
    tool_reference_name = "webFetch"
    deferred = False

    tool_schema = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "The URL to fetch content from.",
            },
            "max_length": {
                "type": "integer",
                "description": "Maximum response length in bytes. Default: 100,000.",
            },
            "extract_text": {
                "type": "boolean",
                "description": "Extract readable text from HTML. Default: true.",
            },
            "raw": {
                "type": "boolean",
                "description": "Return raw HTML instead of extracted text. Default: false.",
            },
        },
        "required": ["url"],
    }

    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult:
        url = args.get("url", "").strip()
        max_length = min(args.get("max_length", 100000), MAX_CONTENT_LENGTH)
        extract_text = args.get("extract_text", True)
        raw = args.get("raw", False)

        if not url:
            return ToolResult.fail("URL is required")

        # Ensure URL has scheme
        if not url.startswith(("http://", "https://")):
            url = "https://" + url

        # SSRF check
        safe, reason = is_ssrf_safe(url)
        if not safe:
            return ToolResult.fail(f"SSRF protection: {reason}")

        # Check if we should redirect to RSS directly (known JS-heavy sites)
        rewritten = rewrite_url(url)
        if rewritten == 'rss':
            return await self._rss_fallback(url)
        elif rewritten:
            # Text-mode alternative (e.g., text.npr.org)
            url = rewritten

        # Fetch with curl
        try:
            body, final_url, content_size = fetch_with_curl(url)
        except RuntimeError:
            try:
                from tools.web_utils import fetch_with_urllib
                body, final_url, content_size = fetch_with_urllib(url)
            except Exception as e:
                return ToolResult.fail(f"Fetch failed: {e}")

        # Truncate
        was_truncated = len(body) > max_length
        if was_truncated:
            body = body[:max_length]

        # JS-skeleton detection — if page needs JS, fall back to RSS
        if is_js_skeleton(body):
            rss_result = await self._rss_fallback(url)
            if rss_result and not rss_result.has_error:
                # Prepend a note about the fallback
                note = get_rss_description(url)
                rss_result.content = f"⚠️ {note}\n\n{rss_result.content}"
                return rss_result
            # RSS failed too — show the raw HTML preview
            body_preview = body[:3000]
            return ToolResult.ok(
                content=(
                    f"# 📄 Web Fetch Result (JS Skeleton)\n"
                    f"**URL**: {url}\n"
                    f"**Raw size**: {content_size:,} bytes\n"
                    f"⚠️ This page requires JavaScript to render content. "
                    f"No readable text could be extracted.\n\n"
                    f"--- Raw HTML preview ---\n{body_preview}"
                )
            )

        # Extract text
        display_text = body
        if extract_text and not raw:
            display_text = html_to_text(body, 50000)

        if not display_text.strip():
            body_preview = body[:2000]
            return ToolResult.ok(
                content=(
                    f"# 📄 Web Fetch Result\n"
                    f"**URL**: {url}\n"
                    f"**Raw size**: {content_size:,} bytes\n"
                    f"⚠️ No text could be extracted.\n\n"
                    f"--- Raw HTML preview ---\n{body_preview}"
                )
            )

        # Build output
        lines = [
            f"# 📄 Web Fetch Result",
            f"**URL**: {url}",
        ]
        if final_url and final_url != url:
            lines.append(f"**Final URL**: {final_url}")
        lines.append(f"**Raw size**: {content_size:,} bytes")
        if was_truncated:
            lines.append(f"⚠️ Content truncated at {max_length:,} bytes")
        lines.append("")
        lines.append(display_text)

        return ToolResult.ok(
            content="\n".join(lines),
            url=url, final_url=final_url,
            size=content_size, truncated=was_truncated,
        )

    async def _rss_fallback(self, url: str) -> ToolResult:
        """Fall back to Google News RSS search for JS-heavy sites.

        Extracts a search term from the URL path and searches Google News RSS.
        """
        from urllib.parse import urlparse, quote_plus

        parsed = urlparse(url)
        hostname = (parsed.hostname or "").replace("www.", "")

        # Build a search query from the hostname + path
        path_parts = [p for p in parsed.path.strip("/").split("/") if p
                      and p not in ("news", "articles", "world", "us", "politics",
                                    "business", "technology", "sports", "entertainment",
                                    "health", "science")]
        if path_parts:
            query = " ".join(p.replace("-", " ") for p in path_parts[:2])
        else:
            query = hostname.replace(".com", "").replace(".org", "").strip()

        if not query:
            query = "latest news"

        # Fetch Google News RSS
        import subprocess
        rss_url = (
            f"https://news.google.com/rss/search?"
            f"q={quote_plus(query)}&hl=en-US&gl=US&ceid=US:en"
        )

        try:
            import html as _html
            rss_body, _, _ = fetch_with_curl(rss_url, timeout=15)
            items = re.findall(r'<item>(.*?)</item>', rss_body, re.DOTALL)

            lines = [f"# 📡 RSS Feed for: {hostname}", f"**Query**: \"{query}\"", ""]
            for i, item in enumerate(items[:8], 1):
                t = re.search(r'<title>(.*?)</title>', item)
                l = re.search(r'<link>(.*?)</link>', item)
                d = re.search(r'<description>(.*?)</description>', item)
                title = _html.unescape(re.sub(r'<[^>]+>', '', t.group(1).strip())) if t else ''
                link = l.group(1).strip() if l else ''
                desc = _html.unescape(re.sub(r'<[^>]+>', '', d.group(1).strip())) if d else ''

                # Clean up title (remove " - Reuters", " - BBC News" etc.)
                title = re.sub(r'\s+-\s+\w+(\s+\w+)*$', '', title)
                title = title[:150]

                lines.append(f"{i}. **{title}**")
                if desc and len(desc) > 10:
                    lines.append(f"   {desc[:300]}")
                lines.append(f"   {link}")
                lines.append("")

            if len(lines) <= 3:
                return ToolResult.ok(
                    content=f"No RSS results found for {hostname} (query: {query})")

            return ToolResult.ok(
                content="\n".join(lines),
                url=url, fallback="rss", result_count=len(items[:8]),
            )
        except Exception as e:
            return ToolResult.fail(f"RSS fallback failed for {hostname}: {e}")
