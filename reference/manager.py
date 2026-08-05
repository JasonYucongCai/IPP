# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
reference API — decentralized Reference Protocol (RP) interface.

This is the SINGLE public entry point for the reference module.
All other modules should import from here, never from internal files.

The Reference Manager implements the RP (Reference Protocol) —
a decentralized IPP (Information Processing Protocol) for fetching,
storing, searching, and managing academic papers and reference materials.

Key features:
  • ArXiv paper search & download via official API
  • Structured JSON dataset storage & management
  • Full-text search across titles, authors, abstracts
  • Categorization & tagging system
  • Export to multiple formats (JSON, BibTeX)

Architecture:
  ReferenceManager (singleton via get_reference_manager())
    ├── search_arxiv(query, max_results)       — Search ArXiv API
    ├── fetch_paper(arxiv_id)                  — Fetch single paper by ID
    ├── download_paper(arxiv_id)               — Download PDF to local store
    ├── list_papers(category, tag)             — List stored papers
    ├── get_paper(arxiv_id)                    — Get paper metadata
    ├── search_papers(query)                   — Full-text search in local store
    ├── add_paper_notes(arxiv_id, notes)       — Add personal notes to paper
    ├── tag_paper(arxiv_id, tag)               — Tag a paper
    ├── export_json()                          — Export dataset as JSON
    ├── export_bibtex(arxiv_ids)               — Export as BibTeX
    ├── stats()                                — Dataset statistics
    └── save() / load()                        — Persistence

The reference dataset is persisted as JSON in chat_history/.codex/reference.json
Papers (PDFs) are stored in reference/papers/

Usage:
    from reference import get_reference_manager

    ref = get_reference_manager()
    results = ref.search_arxiv("knowledge graph reasoning", max_results=10)
    for paper in results:
        print(f"{paper.title} — {paper.authors[0]}")
    ref.save()
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("codex.reference")


# ──────────────────────────────────────────────────────────────────────────────
# Data Types
# ──────────────────────────────────────────────────────────────────────────────


@dataclass
class Paper:
    """A scholarly paper with metadata."""
    arxiv_id: str                        # ArXiv ID (e.g. "2401.12345")
    title: str                           # Full title
    authors: list[str] = field(default_factory=list)
    abstract: str = ""
    categories: list[str] = field(default_factory=list)
    published: str = ""                  # ISO date
    updated: str = ""                    # ISO date
    pdf_url: str = ""                    # ArXiv PDF link
    abs_url: str = ""                    # ArXiv abstract page
    doi: str = ""                        # Digital Object Identifier (if any)
    tags: list[str] = field(default_factory=list)
    notes: str = ""
    local_pdf_path: str = ""             # Path to local copy if downloaded
    added_at: str = ""                   # When added to local store

    def __post_init__(self):
        if not self.added_at:
            self.added_at = datetime.now().isoformat()

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> Paper:
        return Paper(**data)

    @property
    def short_authors(self) -> str:
        """Return shortened author list: 'Lastname et al.' or 'Lastname1, Lastname2'."""
        if not self.authors:
            return "Unknown"
        short = []
        for a in self.authors[:3]:
            parts = a.strip().split()
            if parts:
                short.append(parts[-1])
        result = ", ".join(short)
        if len(self.authors) > 3:
            result += " et al."
        return result

    @property
    def year(self) -> str:
        """Extract publication year from the published date."""
        return self.published[:4] if self.published else ""


# ──────────────────────────────────────────────────────────────────────────────
# Persistence Paths
# ──────────────────────────────────────────────────────────────────────────────


def _storage_path() -> str:
    """Return the default path for the reference JSON dataset."""
    root = Path(__file__).resolve().parent.parent
    ref_dir = root / "chat_history" / ".codex"
    ref_dir.mkdir(parents=True, exist_ok=True)
    return str(ref_dir / "reference.json")


def _papers_dir() -> str:
    """Return the directory for downloaded PDFs."""
    root = Path(__file__).resolve().parent
    papers_dir = root / "papers"
    papers_dir.mkdir(parents=True, exist_ok=True)
    return str(papers_dir)


# ──────────────────────────────────────────────────────────────────────────────
# ArXiv API Helpers
# ──────────────────────────────────────────────────────────────────────────────

ARXIV_API_BASE = "http://export.arxiv.org/api/query"
ARXIV_PDF_BASE = "https://arxiv.org/pdf"
ARXIV_ABS_BASE = "https://arxiv.org/abs"

# Rate limiting: ArXiv asks for no more than 1 request per 3 seconds
ARXIV_RATE_LIMIT = 3.0
_last_arxiv_request: float = 0


def _arxiv_rate_limit():
    """Ensure we don't exceed ArXiv's rate limit."""
    global _last_arxiv_request
    now = time.time()
    elapsed = now - _last_arxiv_request
    if elapsed < ARXIV_RATE_LIMIT:
        time.sleep(ARXIV_RATE_LIMIT - elapsed)
    _last_arxiv_request = time.time()


def _parse_arxiv_response(xml_data: str) -> list[dict]:
    """Parse ArXiv API XML response into a list of paper dicts."""
    papers = []

    # Simple XML parser (no external dep needed — arxiv IDs are the key extract)
    entries = re.split(r"<entry>", xml_data)[1:]  # Skip header before first <entry>

    for entry_xml in entries:
        def _extract(tag: str) -> str:
            m = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", entry_xml, re.DOTALL)
            return m.group(1).strip() if m else ""

        def _extract_all(tag: str) -> list[str]:
            return re.findall(rf"<{tag}[^>]*>(.*?)</{tag}>", entry_xml, re.DOTALL)

        # ArXiv ID from the <id> tag (URL format)
        full_id = _extract("id")
        arxiv_match = re.search(r"arxiv\.org/abs/(.+)", full_id)
        arxiv_id = arxiv_match.group(1) if arxiv_match else full_id

        # Title (may be wrapped in <title> with no attributes)
        title = _extract("title").replace("\n", " ").strip()

        # Authors
        author_names = []
        for author_xml in re.findall(r"<author>(.*?)</author>", entry_xml, re.DOTALL):
            name_m = re.search(r"<name>(.*?)</name>", author_xml)
            if name_m:
                author_names.append(name_m.group(1).strip())

        # Categories
        categories = _extract_all("category")
        category_terms = []
        for cat in categories:
            # Try to extract the 'term' attribute
            term_m = re.search(r'term="([^"]+)"', cat)
            if term_m:
                category_terms.append(term_m.group(1))

        published = _extract("published")
        updated = _extract("updated")
        doi = _extract("doi")
        abstract = _extract("summary").replace("\n", " ").strip()

        papers.append({
            "arxiv_id": arxiv_id,
            "title": title,
            "authors": author_names,
            "abstract": abstract,
            "categories": category_terms or categories,
            "published": published[:10] if published else "",
            "updated": updated[:10] if updated else "",
            "pdf_url": f"{ARXIV_PDF_BASE}/{arxiv_id}",
            "abs_url": f"{ARXIV_ABS_BASE}/{arxiv_id}",
            "doi": doi,
        })

    return papers


# ──────────────────────────────────────────────────────────────────────────────
# Reference Manager
# ──────────────────────────────────────────────────────────────────────────────


class ReferenceManager:
    """Decentralized Reference & Research Database.

    This is a full IPP (Information Processing Protocol) implementation
    following the RP (Reference Protocol). It manages academic papers
    with search, download, storage, and export capabilities.

    Usage:
        ref = ReferenceManager()
        results = ref.search_arxiv("MCP protocol agents")
        ref.save()
    """

    def __init__(
        self,
        storage_path: str | None = None,
        papers_dir: str | None = None,
    ):
        self._papers: dict[str, Paper] = {}       # arxiv_id -> Paper
        self._storage_path = storage_path or _storage_path()
        self._papers_dir = papers_dir or _papers_dir()
        self._load()

    # ── ArXiv Search & Fetch ─────────────────────────────────────────

    def search_arxiv(
        self,
        query: str,
        max_results: int = 25,
        categories: str | None = None,
        sort_by: str = "relevance",   # "relevance" | "submitted" | "updated"
    ) -> list[Paper]:
        """Search ArXiv API for papers matching a query.

        Args:
            query: Search query (supports ArXiv syntax: 'ti:transformer au:vaswani').
            max_results: Maximum number of results (ArXiv limit: 3000).
            categories: Optional category filter (e.g. 'cs.AI', 'cs.LG').
            sort_by: Sort order — 'relevance', 'submitted', or 'updated'.

        Returns:
            List of Paper objects from ArXiv.
        """
        # Build query
        search_query = query.strip()
        if categories:
            search_query = f"({search_query})+AND+cat:{categories}"

        params = urllib.parse.urlencode({
            "search_query": search_query,
            "max_results": str(min(max_results, 3000)),
            "sortBy": sort_by,
        })
        url = f"{ARXIV_API_BASE}?{params}"

        logger.info(f"Searching ArXiv: {query} (max={max_results})")
        _arxiv_rate_limit()

        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                xml_data = response.read().decode("utf-8")
        except Exception as e:
            logger.error(f"ArXiv search failed: {e}")
            return []

        raw_papers = _parse_arxiv_response(xml_data)
        papers = []
        for p in raw_papers:
            # Normalize arxiv_id to base ID (strip version suffix)
            p["arxiv_id"] = re.sub(r"v\d+$", "", p["arxiv_id"])
            paper = Paper(**p)
            papers.append(paper)
            # Store in local dataset
            if paper.arxiv_id not in self._papers:
                self._papers[paper.arxiv_id] = paper

        logger.info(f"ArXiv returned {len(papers)} results")
        return papers

    def fetch_paper(self, arxiv_id: str) -> Paper | None:
        """Fetch a single paper by its ArXiv ID.

        Args:
            arxiv_id: ArXiv ID (e.g. "2401.12345" or "2401.12345v1").

        Returns:
            Paper object, or None if fetch failed.
        """
        # Strip version suffix for ID normalization
        base_id = re.sub(r"v\d+$", "", arxiv_id)

        # Check local cache first
        if base_id in self._papers:
            return self._papers[base_id]

        url = f"{ARXIV_API_BASE}?id_list={base_id}&max_results=1"
        logger.info(f"Fetching paper: {base_id}")
        _arxiv_rate_limit()

        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                xml_data = response.read().decode("utf-8")
        except Exception as e:
            logger.error(f"Failed to fetch paper {base_id}: {e}")
            return None

        raw_papers = _parse_arxiv_response(xml_data)
        if not raw_papers:
            logger.warning(f"No paper found for ID: {base_id}")
            return None

        paper = Paper(**raw_papers[0])
        self._papers[paper.arxiv_id] = paper
        return paper

    def download_paper(self, arxiv_id: str) -> str | None:
        """Download a paper's PDF from ArXiv to the local store.

        Args:
            arxiv_id: ArXiv ID.

        Returns:
            Local file path if successful, None otherwise.
        """
        # Ensure paper metadata is fetched
        base_id = re.sub(r"v\d+$", "", arxiv_id)
        paper = self._papers.get(base_id)
        if not paper:
            paper = self.fetch_paper(base_id)
        if not paper:
            return None

        # Check if already downloaded
        if paper.local_pdf_path and os.path.exists(paper.local_pdf_path):
            logger.info(f"Paper already downloaded: {paper.local_pdf_path}")
            return paper.local_pdf_path

        # Download PDF
        pdf_url = f"{ARXIV_PDF_BASE}/{base_id}"
        safe_name = base_id.replace(".", "_").replace("/", "_")
        local_path = os.path.join(self._papers_dir, f"{safe_name}.pdf")

        logger.info(f"Downloading PDF: {pdf_url}")
        _arxiv_rate_limit()

        try:
            urllib.request.urlretrieve(pdf_url, local_path)
            paper.local_pdf_path = local_path
            self._papers[base_id] = paper
            logger.info(f"Downloaded to: {local_path}")
            return local_path
        except Exception as e:
            logger.error(f"Failed to download {base_id}: {e}")
            return None

    # ── Local Dataset Operations ─────────────────────────────────────

    def list_papers(
        self,
        category: str | None = None,
        tag: str | None = None,
        limit: int = 100,
    ) -> list[Paper]:
        """List papers in the local dataset, optionally filtered.

        Args:
            category: Filter by ArXiv category (e.g. 'cs.AI').
            tag: Filter by user-assigned tag.
            limit: Maximum number of results.

        Returns:
            List of Paper objects.
        """
        results = list(self._papers.values())

        if category:
            results = [p for p in results if category in p.categories]
        if tag:
            results = [p for p in results if tag in p.tags]

        # Sort by published date (newest first)
        results.sort(key=lambda p: p.published, reverse=True)
        return results[:limit]

    def get_paper(self, arxiv_id: str) -> Paper | None:
        """Get a paper from the local dataset by ArXiv ID."""
        base_id = re.sub(r"v\d+$", "", arxiv_id)
        return self._papers.get(base_id)

    def search_papers(self, query: str) -> list[Paper]:
        """Full-text search across locally stored papers.

        Searches title, abstract, authors, and notes.

        Args:
            query: Free-text search string.

        Returns:
            List of matching Paper objects.
        """
        q = query.lower()
        results = []
        for paper in self._papers.values():
            if (q in paper.title.lower()
                    or q in paper.abstract.lower()
                    or any(q in a.lower() for a in paper.authors)
                    or q in paper.notes.lower()
                    or any(q in t.lower() for t in paper.tags)):
                results.append(paper)

        results.sort(key=lambda p: p.published, reverse=True)
        return results

    def add_paper_notes(self, arxiv_id: str, notes: str) -> Paper | None:
        """Add or update personal notes for a paper.

        Args:
            arxiv_id: ArXiv ID.
            notes: Personal notes text.

        Returns:
            Updated Paper, or None if not found.
        """
        base_id = re.sub(r"v\d+$", "", arxiv_id)
        paper = self._papers.get(base_id)
        if not paper:
            return None
        paper.notes = notes
        return paper

    def tag_paper(self, arxiv_id: str, tag: str) -> Paper | None:
        """Add a tag to a paper.

        Args:
            arxiv_id: ArXiv ID.
            tag: Tag string (e.g. "knowledge-graphs", "MCP", "agents").

        Returns:
            Updated Paper, or None if not found.
        """
        base_id = re.sub(r"v\d+$", "", arxiv_id)
        paper = self._papers.get(base_id)
        if not paper:
            return None
        if tag not in paper.tags:
            paper.tags.append(tag)
        return paper

    def remove_paper(self, arxiv_id: str) -> bool:
        """Remove a paper from the local dataset.

        Args:
            arxiv_id: ArXiv ID.

        Returns:
            True if removed, False if not found.
        """
        base_id = re.sub(r"v\d+$", "", arxiv_id)
        if base_id not in self._papers:
            return False
        del self._papers[base_id]
        logger.info(f"Removed paper: {base_id}")
        return True

    # ── Import / Add Custom Papers ───────────────────────────────────

    def add_paper(self, paper: Paper) -> Paper:
        """Add a custom Paper object to the dataset (not from ArXiv).

        Args:
            paper: Paper object to add.

        Returns:
            The added Paper.
        """
        self._papers[paper.arxiv_id] = paper
        logger.info(f"Added custom paper: {paper.arxiv_id} — {paper.title}")
        return paper

    def import_from_dict(self, data: dict) -> int:
        """Import papers from a dictionary (e.g., loaded from JSON).

        Args:
            data: Dictionary with a "papers" list.

        Returns:
            Number of papers imported.
        """
        count = 0
        for paper_data in data.get("papers", []):
            paper = Paper.from_dict(paper_data)
            if paper.arxiv_id not in self._papers:
                self._papers[paper.arxiv_id] = paper
                count += 1
        logger.info(f"Imported {count} new papers")
        return count

    # ── Export ───────────────────────────────────────────────────────

    def export_json(self) -> dict:
        """Export the entire reference dataset as a serializable dictionary."""
        return {
            "version": "1.0",
            "exported_at": datetime.now().isoformat(),
            "total_papers": len(self._papers),
            "papers": [p.to_dict() for p in sorted(
                self._papers.values(),
                key=lambda p: p.published,
                reverse=True,
            )],
        }

    def export_bibtex(self, arxiv_ids: list[str] | None = None) -> str:
        """Export selected (or all) papers as BibTeX format.

        Args:
            arxiv_ids: List of ArXiv IDs to export. None = all papers.

        Returns:
            BibTeX string.
        """
        papers = (
            [self._papers[aid] for aid in arxiv_ids if aid in self._papers]
            if arxiv_ids
            else list(self._papers.values())
        )

        entries = []
        for paper in papers:
            # Generate a BibTeX citation key
            first_author = paper.authors[0].split()[-1] if paper.authors else "Unknown"
            key = f"{first_author}{paper.year}_{paper.arxiv_id.split('.')[-1]}"

            lines = [f"@misc{{{key},"]
            lines.append(f"  author = {{{' and '.join(paper.authors)}}},")
            lines.append(f"  title = {{{paper.title}}},")
            lines.append(f"  year = {{{paper.year}}},")
            if paper.doi:
                lines.append(f"  doi = {{{paper.doi}}},")
            lines.append(f"  eprint = {{{paper.arxiv_id}}},")
            lines.append(f"  archivePrefix = {{arXiv}},")
            if paper.categories:
                lines.append(f"  primaryClass = {{{paper.categories[0]}}},")
            lines.append(f"  url = {{{paper.abs_url}}}")
            lines.append("}")
            entries.append("\n".join(lines))

        return "\n\n".join(entries)

    # ── Statistics ───────────────────────────────────────────────────

    def stats(self) -> dict:
        """Return dataset statistics."""
        category_counts: dict[str, int] = {}
        tag_counts: dict[str, int] = {}
        year_counts: dict[str, int] = {}

        for paper in self._papers.values():
            for cat in paper.categories:
                category_counts[cat] = category_counts.get(cat, 0) + 1
            for tag in paper.tags:
                tag_counts[tag] = tag_counts.get(tag, 0) + 1
            yr = paper.year
            if yr:
                year_counts[yr] = year_counts.get(yr, 0) + 1

        return {
            "total_papers": len(self._papers),
            "downloaded_pdfs": sum(
                1 for p in self._papers.values()
                if p.local_pdf_path and os.path.exists(p.local_pdf_path)
            ),
            "categories": dict(sorted(category_counts.items(), key=lambda x: -x[1])),
            "tags": dict(sorted(tag_counts.items(), key=lambda x: -x[1])),
            "by_year": dict(sorted(year_counts.items())),
            "storage_path": self._storage_path,
            "papers_dir": self._papers_dir,
        }

    # ── Bulk Import from Predefined Topics ───────────────────────────

    def search_and_store(
        self,
        queries: list[str],
        max_per_query: int = 10,
        categories: str | None = None,
    ) -> dict[str, int]:
        """Search ArXiv for multiple topics and store the results.

        Args:
            queries: List of search queries.
            max_per_query: Maximum results per query.
            categories: Optional category filter.

        Returns:
            Dict mapping each query to the number of results stored.
        """
        results: dict[str, int] = {}
        for query in queries:
            papers = self.search_arxiv(
                query=query,
                max_results=max_per_query,
                categories=categories,
            )
            results[query] = len(papers)
        self.save()
        return results

    def seed_demo_data(self) -> dict:
        """Search ArXiv for demo topics (protein, AI, quantum computing)
        and store tagged results.

        Runs 9 curated searches:
          - AlphaFold3 / AlphaFold2 protein prediction (cs.AI)
          - Deep learning protein design (q-bio.BM)
          - LLM reasoning / RAG (cs.AI)
          - MCP protocol agents (cs.AI)
          - Quantum ML / error correction / supremacy (quant-ph)

        Papers are auto-tagged by topic. Safe to call multiple times.

        Returns:
            Dict with {"queries_run": int, "total_papers": int}
        """
        queries = [
            ("AlphaFold3 protein structure prediction", "cs.AI", 5),
            ("AlphaFold2 protein folding DeepMind", "cs.AI", 5),
            ("deep learning protein design 2024", "q-bio.BM", 5),
            ("large language model reasoning agent", "cs.AI", 5),
            ("retrieval augmented generation survey", "cs.AI", 5),
            ("MCP model context protocol agents", "cs.AI", 3),
            ("quantum machine learning 2024", "quant-ph", 5),
            ("quantum error correction surface code", "quant-ph", 5),
            ("quantum supremacy benchmark", "quant-ph", 3),
        ]

        total = 0
        queries_run = 0
        for query, category, max_results in queries:
            try:
                papers = self.search_arxiv(
                    query, max_results=max_results, categories=category,
                )
                total += len(papers)
                queries_run += 1
                for p in papers:
                    if "alphafold" in query.lower() or "protein" in query.lower():
                        self.tag_paper(p.arxiv_id, "protein")
                        self.tag_paper(p.arxiv_id, "structural-biology")
                    elif "quantum" in query.lower():
                        self.tag_paper(p.arxiv_id, "quantum")
                    elif "language model" in query.lower() or "MCP" in query.lower() or "RAG" in query.lower():
                        self.tag_paper(p.arxiv_id, "ai")
                        self.tag_paper(p.arxiv_id, "llm")
                    else:
                        self.tag_paper(p.arxiv_id, "ai")
            except Exception as e:
                logger.warning(f"Seed query failed: {query}: {e}")

        self.save()
        return {"queries_run": queries_run, "total_papers": total}

    # ── Persistence ──────────────────────────────────────────────────

    def save(self) -> None:
        """Persist the reference dataset to disk as JSON."""
        data = self.export_json()
        os.makedirs(os.path.dirname(self._storage_path), exist_ok=True)
        with open(self._storage_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        logger.info(f"Reference dataset saved to {self._storage_path}")

    def _load(self) -> None:
        """Load the reference dataset from disk if it exists."""
        if not os.path.exists(self._storage_path):
            logger.info(f"No existing dataset at {self._storage_path}, starting fresh")
            return
        try:
            with open(self._storage_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.import_from_dict(data)
            logger.info(
                f"Loaded reference dataset from {self._storage_path}: "
                f"{len(self._papers)} papers"
            )
        except (json.JSONDecodeError, KeyError) as e:
            logger.warning(f"Failed to load dataset from {self._storage_path}: {e}")


# ──────────────────────────────────────────────────────────────────────────────
# Singleton Accessor
# ──────────────────────────────────────────────────────────────────────────────

_ref_instance: ReferenceManager | None = None


def get_reference_manager(
    storage_path: str | None = None,
    papers_dir: str | None = None,
) -> ReferenceManager:
    """Get the singleton ReferenceManager instance.

    Args:
        storage_path: Optional custom storage path (used only on first call).
        papers_dir: Optional custom papers directory (used only on first call).

    Returns:
        The shared ReferenceManager instance.
    """
    global _ref_instance
    if _ref_instance is None:
        _ref_instance = ReferenceManager(
            storage_path=storage_path,
            papers_dir=papers_dir,
        )
    return _ref_instance


__all__ = [
    "ReferenceManager", "get_reference_manager",
    "Paper",
]
