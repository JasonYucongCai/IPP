# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
tools/web_utils.py — Shared Web Fetching Utilities

IPP-standard web utilities used by web_fetch and fetch_webpage tools.
Provides:
  - JS-skeleton detection (heuristic to detect JS-rendered pages)
  - URL rewriting (maps JS-heavy sites to text/RSS-friendly alternatives)
  - curl-based fetch (Chrome UA, follow redirects)
  - Robust HTML-to-text extraction
  - SSRF protection

All web tools in the system should import from here.
"""

from __future__ import annotations

import re
import socket
import subprocess
import ipaddress
from typing import Any, Optional
from urllib.parse import urlparse

# ══════════════════════════════════════════════════════════════════════════════
# SSRF Protection
# ══════════════════════════════════════════════════════════════════════════════

BLOCKED_HOSTNAMES = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}
BLOCKED_CIDRS = [
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
]
ALLOWED_SCHEMES = {"http", "https"}


def is_ssrf_safe(url_str: str) -> tuple[bool, str]:
    """Check if a URL is safe to fetch (prevents SSRF attacks)."""
    try:
        parsed = urlparse(url_str)
    except Exception:
        return False, f"Invalid URL: {url_str}"
    if parsed.scheme not in ALLOWED_SCHEMES:
        return False, f"Blocked scheme: {parsed.scheme}"
    hostname = parsed.hostname
    if not hostname:
        return False, "No hostname in URL"
    if hostname.lower() in BLOCKED_HOSTNAMES:
        return False, f"Blocked hostname: {hostname}"
    try:
        ip = ipaddress.ip_address(socket.gethostbyname(hostname))
    except Exception:
        return False, f"Cannot resolve hostname: {hostname}"
    for network in BLOCKED_CIDRS:
        if ip in network:
            return False, f"Blocked network: {network}"
    return True, ""


# ══════════════════════════════════════════════════════════════════════════════
# Curl-based Fetch (Chrome UA, handles JS better than urllib)
# ══════════════════════════════════════════════════════════════════════════════

CURL_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


def fetch_with_curl(url: str, timeout: int = 20) -> tuple[str, str, int]:
    """Fetch URL with curl. Returns (body, final_url, size_bytes).
    Raises RuntimeError on failure.
    """
    r = subprocess.run([
        'curl', '-s', '-L', '--max-time', str(timeout),
        '-w', '%{url_effective}\n%{size_download}',
        '-H', f'User-Agent: {CURL_UA}',
        '-H', 'Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        '-H', 'Accept-Language: en-US,en;q=0.9',
        '-H', 'Cache-Control: no-cache',
        url,
    ], capture_output=True, timeout=timeout + 5)

    if r.returncode != 0:
        err = r.stderr.decode('utf-8', errors='replace')
        raise RuntimeError(f"curl error {r.returncode}: {err[:200]}")

    raw = r.stdout
    text = raw.decode('utf-8', errors='replace')
    lines = text.rsplit('\n', 2)
    if len(lines) >= 3:
        final_url = lines[-2].strip()
        try:
            size = int(lines[-1].strip())
        except ValueError:
            size = len(raw)
        body = '\n'.join(lines[:-2])
    else:
        final_url, size, body = url, len(raw), text

    return body, final_url, size


# ══════════════════════════════════════════════════════════════════════════════
# HTML-to-Text (robust, handles malformed HTML)
# ══════════════════════════════════════════════════════════════════════════════

BLOCK_TAGS = {"p", "br", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6",
              "tr", "article", "section", "header", "footer", "nav", "main"}


def html_to_text(html: str, max_len: int = 8000) -> str:
    """Extract readable text from HTML. Multi-phase with HTMLParser fallback."""
    from html.parser import HTMLParser

    class _Extractor(HTMLParser):
        def __init__(self):
            super().__init__()
            self.parts: list[str] = []
            self.skip_depth = 0

        def handle_starttag(self, tag, attrs):
            if tag in ('script', 'style', 'noscript'):
                self.skip_depth += 1
            elif tag in BLOCK_TAGS:
                self.parts.append('\n')

        def handle_endtag(self, tag):
            if tag in ('script', 'style', 'noscript'):
                self.skip_depth = max(0, self.skip_depth - 1)
            elif tag in BLOCK_TAGS:
                self.parts.append('\n')

        def handle_data(self, data):
            if self.skip_depth == 0:
                stripped = data.strip()
                if stripped:
                    self.parts.append(stripped + ' ')

    # Phase 1: Regex-based removal of script/style blocks
    cleaned = html
    for tag in ('script', 'style', 'noscript'):
        cleaned = re.sub(
            rf'<{tag}\b[^>]*>.*?</{tag}\s*>', ' ',
            cleaned, flags=re.DOTALL | re.IGNORECASE)

    # Phase 2: HTMLParser extraction
    extractor = _Extractor()
    try:
        extractor.feed(cleaned)
    except Exception:
        pass
    text = ''.join(extractor.parts)

    # Phase 3: Clean up
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = re.sub(r'[ \t]{2,}', ' ', text)
    text = text.strip()

    if len(text) > max_len:
        text = text[:max_len] + '...[truncated]'

    return text


# ══════════════════════════════════════════════════════════════════════════════
# JS-Skeleton Detection
# ══════════════════════════════════════════════════════════════════════════════

def is_js_skeleton(body: str) -> bool:
    """Detect if a page is a JS skeleton (needs JavaScript to render).

    Heuristics:
      1. Very low text-to-HTML ratio (< 2% extracted text vs raw HTML)
      2. High presence of JS-framework markers (react, vue, angular, next.js)
      3. Common JS-skeleton patterns (root div with no content, massive script blocks)
    """
    if not body or len(body) < 100:
        return False

    # Extract text and compare ratio
    extracted = html_to_text(body, 50000)
    text_ratio = len(extracted) / max(len(body), 1)

    # Check for JS framework markers
    framework_markers = [
        r'<div[^>]*id="root"[^>]*>\s*</div>',
        r'<div[^>]*id="__next"[^>]*>',
        r'<div[^>]*id="app"[^>]*data-react',
        r'__NEXT_DATA__',
        r'window\.__NUXT__',
        r'react-root',
        r'ng-app',
        r'vue-app',
    ]

    has_framework = any(re.search(m, body, re.IGNORECASE) for m in framework_markers)

    # If text ratio is very low AND framework markers present → JS skeleton
    if text_ratio < 0.05 and has_framework:
        return True
    # If body is large (>10KB) but extracted text is tiny (<200 chars) → JS skeleton
    if len(body) > 10000 and len(extracted) < 200:
        return True
    # If body is >100KB and text ratio < 0.01 → almost certainly JS skeleton
    if len(body) > 100000 and text_ratio < 0.01:
        return True

    return False


# ══════════════════════════════════════════════════════════════════════════════
# URL Rewriting — maps JS-heavy sites to text/RSS-friendly alternatives
# ══════════════════════════════════════════════════════════════════════════════

# Pattern: (domain regex, replacement URL builder)
# Replacement receives the original URL. Returns new URL or None for RSS search.
TEXT_MODE_SITES: list[tuple[str, str]] = [
    # NPR — has a text-only version
    (r'(www\.)?npr\.org', 'https://text.npr.org/'),
    # CNN — has lite.cnn.com
    (r'(www\.|edition\.)?cnn\.com', 'https://lite.cnn.com/'),
    # Google News — use RSS
    (r'news\.google\.com', 'google_news_rss'),
    # Hacker News — already text-friendly, no rewrite needed
    # (r'news\.ycombinator\.com', None),  # skip
]

# Sites where we should use RSS search instead of direct fetch
RSS_FALLBACK_SITES: list[str] = [
    'apnews.com',
    'reuters.com',
    'bbc.com',
    'nytimes.com',
    'theguardian.com',
    'aljazeera.com',
    'wsj.com',
    'washingtonpost.com',
    'bloomberg.com',
    'foxnews.com',
    'nbcnews.com',
    'abcnews.go.com',
    'cbsnews.com',
    'usatoday.com',
    'newsweek.com',
    'politico.com',
    'thehill.com',
    'axios.com',
    'vox.com',
    'buzzfeednews.com',
    'techcrunch.com',
    'theverge.com',
    'arstechnica.com',
    'wired.com',
    'engadget.com',
    'yahoo.com/news',
    'news.yahoo.com',
]


def rewrite_url(url: str) -> Optional[str]:
    """Rewrite a URL to a text-friendly or RSS-friendly version.

    Returns:
        - A new URL string for direct text-mode alternatives
        - The string 'rss' to indicate RSS search should be used
        - None if no rewriting is needed
    """
    parsed = urlparse(url)
    hostname = (parsed.hostname or "").lower()
    full_domain = hostname
    if parsed.path:
        full_domain = hostname + parsed.path

    # Check text-mode sites first
    for pattern, replacement in TEXT_MODE_SITES:
        if re.search(pattern, hostname):
            if replacement == 'google_news_rss':
                return 'rss'
            return replacement

    # Check RSS fallback sites
    for site in RSS_FALLBACK_SITES:
        if site in full_domain:
            return 'rss'

    return None


def get_rss_description(url: str) -> str:
    """Get a human description of why RSS is being used for a site."""
    parsed = urlparse(url)
    hostname = (parsed.hostname or "").lower()

    site_names = {
        'apnews.com': 'AP News',
        'reuters.com': 'Reuters',
        'bbc.com': 'BBC News',
        'nytimes.com': 'New York Times',
        'theguardian.com': 'The Guardian',
        'aljazeera.com': 'Al Jazeera',
        'cnn.com': 'CNN',
        'wsj.com': 'Wall Street Journal',
        'washingtonpost.com': 'Washington Post',
        'bloomberg.com': 'Bloomberg',
        'foxnews.com': 'Fox News',
        'nbcnews.com': 'NBC News',
        'techcrunch.com': 'TechCrunch',
        'theverge.com': 'The Verge',
    }

    for domain, name in site_names.items():
        if domain in hostname:
            return f"{name} requires JavaScript to display content. Using Google News RSS for {name} headlines instead."

    return f"{hostname} requires JavaScript rendering. Using Google News RSS for headlines instead."
