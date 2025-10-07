# s2.py — Semantic Scholar tools for your MCP server
from __future__ import annotations
from typing import Any, Dict, List, Optional, Tuple
import os
import time
import logging
from cachetools import TTLCache
from semanticscholar import SemanticScholar
from semanticscholar.SemanticScholarException import (
    SemanticScholarException,
    BadQueryParametersException,
    ObjectNotFoundException,
)
from fastmcp import FastMCP
import sys
from pathlib import Path
from tools.base import PaperRepositoryBase, PaperMetadata, DownloadResult, SearchResult, SourceType

# Simple logging for slow operations
logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger("s2_tools")

# ---- Config ----
S2_API_KEY = os.getenv("S2_API_KEY")  # optional but increases limits
S2_API_BASE = os.getenv("S2_API_BASE")  # optional override of API base
S2_CACHE_TTL = int(os.getenv("S2_CACHE_TTL", "3600"))  # seconds

# Note: S2 API documentation recommends NOT specifying fields for better performance
# We'll get all fields and filter on our end if needed

# Simple in-proc TTL cache
_cache = TTLCache(maxsize=2048, ttl=S2_CACHE_TTL)

# One client, connection pooled, built-in retry=True.  :contentReference[oaicite:2]{index=2}
_client = SemanticScholar(
    api_key=S2_API_KEY,
    api_url=S2_API_BASE,  # None -> default https://api.semanticscholar.org
    timeout=30,
    retry=True,
)

def _compact_authors(raw_authors: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{"authorId": a.get("authorId"), "name": a.get("name")} for a in (raw_authors or [])]

def _shape_paper(raw: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "paperId": raw.get("paperId"),
        "title": raw.get("title"),
        "year": raw.get("year"),
        # "venue": raw.get("venue"),
        "url": raw.get("url"),
        "authors": _compact_authors(raw.get("authors", [])),
        "citationCount": raw.get("citationCount"),
        # keep raw available for callers who want more
        "_raw": raw,
    }

def _cache_get(key: Tuple) -> Optional[Any]:
    return _cache.get(key)

def _cache_put(key: Tuple, value: Any) -> Any:
    _cache[key] = value
    return value


class S2Repository(PaperRepositoryBase):
    """
    Semantic Scholar repository implementation using the unified interface.

    S2 provides search, metadata, and citation network data but no PDF downloads.
    Excellent for citation analysis and finding influential papers.
    """

    # Declare capabilities
    has_search = True
    has_metadata = True
    has_pdf_url = False          # S2 doesn't provide PDF URLs
    has_custom_download = False  # S2 doesn't download PDFs
    has_citation_data = True     # S2's strength is citation networks

    @property
    def source_name(self) -> str:
        return "s2"

    @property
    def source_type(self) -> SourceType:
        return SourceType.SEARCH_ENGINE

    def _convert_to_paper_metadata(self, s2_data: Dict[str, Any]) -> PaperMetadata:
        """Convert S2 API response to PaperMetadata."""
        # Extract author names
        authors = []
        for author_data in s2_data.get("authors", []):
            if isinstance(author_data, dict) and author_data.get("name"):
                authors.append(author_data["name"])
            elif isinstance(author_data, str):
                authors.append(author_data)

        return PaperMetadata(
            identifier=s2_data.get("paperId", ""),
            title=s2_data.get("title"),
            authors=authors,
            abstract=s2_data.get("abstract"),
            year=s2_data.get("year"),
            # venue=s2_data.get("venue"),
            pdf_url=None,  # S2 doesn't provide PDF URLs directly
            doi=None,  # Extract from raw metadata if available
            s2_paper_id=s2_data.get("paperId"),
            citation_count=s2_data.get("citationCount", 0),
            source=self.source_name,
            raw_metadata=s2_data
        )

    async def _search_impl(self, query: str, limit: int, **kwargs) -> SearchResult:
        """Implement search using Semantic Scholar API."""
        # Extract S2-specific parameters
        min_citations = kwargs.get("min_citations")
        year = kwargs.get("year")
        match_title = kwargs.get("match_title", False)

        # Enforce performance limit - cap at 100 results
        effective_limit = min(limit, 100)

        key = ("search", query, effective_limit, min_citations, year, match_title)
        if (cached := _cache_get(key)) is not None:
            # Convert cached result to SearchResult format
            papers = [
                self._convert_to_paper_metadata(item)
                for item in cached.get("items", [])
            ]
            return SearchResult(
                papers=papers,
                total_count=cached.get("total"),
                source=self.source_name,
                query=query
            )

        try:
            start = time.perf_counter()
            results = _client.search_paper(
                query=query,
                limit=effective_limit,
                min_citation_count=min_citations,
                publication_date_or_year=year,
                match_title=match_title,
            )
            duration = time.perf_counter() - start

            # Log if slow (>3 seconds)
            if duration > 3.0:
                logger.warning(f"S2 search slow: {duration:.1f}s for query='{query[:50]}', limit={effective_limit}")

            # results is PaginatedResults; we use raw_data (list[dict]) for speed/shape
            page = results.raw_data
            shaped = {
                "total": results.total,
                "items": [_shape_paper(p) for p in page],
            }
            _cache_put(key, shaped)

            # Convert to unified format
            papers = [
                self._convert_to_paper_metadata(item)
                for item in shaped.get("items", [])
            ]

            return SearchResult(
                papers=papers,
                total_count=shaped.get("total"),
                source=self.source_name,
                query=query
            )

        except BadQueryParametersException as e:
            return SearchResult(
                papers=[],
                source=self.source_name,
                query=query,
                error=f"Bad query: {str(e)}"
            )
        except SemanticScholarException as e:
            return SearchResult(
                papers=[],
                source=self.source_name,
                query=query,
                error=f"S2 error: {str(e)}"
            )
        except Exception as e:
            return SearchResult(
                papers=[],
                source=self.source_name,
                query=query,
                error=str(e)
            )

    async def _get_metadata_impl(self, identifier: str) -> Optional[PaperMetadata]:
        """Implement metadata lookup using Semantic Scholar API."""
        key = ("paper", identifier, None)
        if (cached := _cache_get(key)) is not None:
            return self._convert_to_paper_metadata(cached)

        try:
            paper = _client.get_paper(identifier, fields=None)  # returns Paper obj
            shaped = _shape_paper(paper.raw_data)
            _cache_put(key, shaped)
            return self._convert_to_paper_metadata(shaped)
        except ObjectNotFoundException:
            return None
        except SemanticScholarException:
            return None
        except Exception:
            return None


