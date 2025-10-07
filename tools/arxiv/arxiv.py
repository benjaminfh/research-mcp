"""arXiv API tools for MCP."""

import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Dict, Any, Optional
from datetime import datetime
import re
import os
from pathlib import Path
import threading
import asyncio

# Import common security settings
from tools.common_security import (
    DOWNLOAD_DIR,
    ALLOWED_EXTENSIONS,
    BLOCKED_EXTENSIONS,
    is_safe_extension,
    validate_download_path,
    get_safe_download_path
)
from tools.base import PaperRepositoryBase, PaperMetadata, DownloadResult, SearchResult, SourceType
from core.models.enums import PaperSource


ARXIV_API_BASE = "http://export.arxiv.org/api/query?"
ARXIV_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


def _clean_text(text: str) -> str:
    """Clean and normalize text from arXiv XML."""
    if not text:
        return ""
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


def _parse_arxiv_entry(entry: ET.Element) -> Dict[str, Any]:
    """Parse a single arXiv entry from XML."""
    result = {}

    # Extract ID
    id_elem = entry.find("atom:id", ARXIV_NS)
    if id_elem is not None and id_elem.text:
        arxiv_id = id_elem.text.split("/abs/")[-1]
        result["arxiv_id"] = arxiv_id
        result["url"] = f"https://arxiv.org/abs/{arxiv_id}"
        result["pdf_url"] = f"https://arxiv.org/pdf/{arxiv_id}.pdf"

    # Extract title
    title_elem = entry.find("atom:title", ARXIV_NS)
    if title_elem is not None:
        result["title"] = _clean_text(title_elem.text)

    # Extract summary/abstract
    summary_elem = entry.find("atom:summary", ARXIV_NS)
    if summary_elem is not None:
        result["abstract"] = _clean_text(summary_elem.text)

    # Extract authors
    authors = []
    for author in entry.findall("atom:author", ARXIV_NS):
        name_elem = author.find("atom:name", ARXIV_NS)
        if name_elem is not None and name_elem.text:
            authors.append(name_elem.text.strip())
    result["authors"] = authors

    # Extract published date
    published_elem = entry.find("atom:published", ARXIV_NS)
    if published_elem is not None and published_elem.text:
        try:
            pub_date = datetime.fromisoformat(published_elem.text.replace('Z', '+00:00'))
            result["published"] = pub_date.strftime("%Y-%m-%d")
            result["year"] = pub_date.year
        except:
            result["published"] = published_elem.text

    # Extract updated date
    updated_elem = entry.find("atom:updated", ARXIV_NS)
    if updated_elem is not None and updated_elem.text:
        try:
            upd_date = datetime.fromisoformat(updated_elem.text.replace('Z', '+00:00'))
            result["updated"] = upd_date.strftime("%Y-%m-%d")
        except:
            result["updated"] = updated_elem.text

    # Extract categories
    categories = []
    for category in entry.findall("atom:category", ARXIV_NS):
        term = category.get("term")
        if term:
            categories.append(term)
    result["categories"] = categories

    # Extract primary category
    primary_cat_elem = entry.find("arxiv:primary_category", ARXIV_NS)
    if primary_cat_elem is not None:
        result["primary_category"] = primary_cat_elem.get("term", "")

    # Extract comment if available
    comment_elem = entry.find("arxiv:comment", ARXIV_NS)
    if comment_elem is not None and comment_elem.text:
        result["comment"] = _clean_text(comment_elem.text)

    # Extract DOI if available
    doi_elem = entry.find("arxiv:doi", ARXIV_NS)
    if doi_elem is not None and doi_elem.text:
        result["doi"] = doi_elem.text.strip()

    return result


def _download_pdf_background(url: str, filepath: Path):
    """Download PDF in the background with security checks."""
    try:
        # Security: Use common security check
        if not is_safe_extension(filepath):
            raise ValueError(f"File type {filepath.suffix} not allowed for download")

        with urllib.request.urlopen(url) as response:
            filepath.parent.mkdir(parents=True, exist_ok=True)
            filepath.write_bytes(response.read())

            # Security: Set safe permissions (644 - read/write for owner, read for others)
            # No execute permissions for anyone
            os.chmod(filepath, 0o644)

    except Exception as e:
        print(f"Failed to download PDF: {e}")


class ArXivRepository(PaperRepositoryBase):
    """
    ArXiv repository implementation using the unified interface.

    ArXiv is a preprint server covering physics, mathematics, computer science,
    and related fields. All papers are freely available.
    """

    # Declare capabilities
    has_search = True
    has_metadata = True
    has_pdf_url = True           # Can construct PDF URLs from ArXiv IDs
    has_custom_download = False  # Uses standard HTTP download
    has_citation_data = False    # ArXiv doesn't provide citation data

    @staticmethod
    def matches_native_identifier(identifier: str) -> bool:
        """
        Check if identifier is an ArXiv ID or ArXiv DOI.
        Matches:
        - Bare ArXiv IDs: 2301.08727, 1234.5678v2
        - ArXiv DOI format: 10.48550/arxiv.1503.02531
        """
        import re

        # Pattern for bare ArXiv IDs: 2301.08727, 1234.5678v2
        bare_pattern = r'^(\d{4}\.\d{4,5})(v\d+)?$'
        if re.match(bare_pattern, identifier):
            return True

        # Pattern for ArXiv DOI format: 10.48550/arxiv.XXXX.XXXXX
        doi_pattern = r'^10\.48550/arxiv\.\d{4}\.\d{4,5}(v\d+)?$'
        return bool(re.match(doi_pattern, identifier, re.IGNORECASE))

    @property
    def source_name(self) -> PaperSource:
        return PaperSource.ARXIV

    @property
    def source_type(self) -> SourceType:
        return SourceType.PREPRINT

    def _convert_to_paper_metadata(self, arxiv_data: Dict[str, Any]) -> PaperMetadata:
        """Convert ArXiv API response to PaperMetadata."""
        # Prefer DOI (cleaned), fallback to arxiv_id (no default - let it fail)
        doi = arxiv_data.get("doi")
        identifier = self._clean_doi(doi) if doi else arxiv_data["arxiv_id"]

        # Clean DOI field too
        clean_doi = self._clean_doi(doi) if doi else None

        return PaperMetadata(
            identifier=identifier,
            title=arxiv_data.get("title"),
            authors=arxiv_data.get("authors", []),
            abstract=arxiv_data.get("abstract"),
            published_date=arxiv_data.get("published"),
            year=arxiv_data.get("year"),
            # venue=None,  # ArXiv doesn't have venues
            pdf_url=arxiv_data.get("pdf_url"),
            doi=clean_doi,
            arxiv_id=arxiv_data.get("arxiv_id"),
            source=self.source_name,
            raw_metadata=arxiv_data
        )

    async def _search_impl(self, query: str, limit: int, **kwargs) -> SearchResult:
        """Implement search using arXiv API."""
        # Extract ArXiv-specific parameters
        sort_by = kwargs.get("sort_by", "relevance")
        sort_order = kwargs.get("sort_order", "descending")
        category = kwargs.get("category")

        try:
            # Build query parameters
            params = {
                "search_query": query,
                "start": 0,
                "max_results": limit,
                "sortBy": sort_by,
                "sortOrder": sort_order
            }

            # Add category to query if specified
            if category:
                params["search_query"] = f'{query} AND cat:{category}'

            # Make API request
            url = ARXIV_API_BASE + urllib.parse.urlencode(params)

            with urllib.request.urlopen(url) as response:
                xml_data = response.read()

            # Parse XML response
            root = ET.fromstring(xml_data)

            # Extract total results
            total_elem = root.find("opensearch:totalResults", {"opensearch": "http://a9.com/-/spec/opensearch/1.1/"})
            total_results = int(total_elem.text) if total_elem is not None and total_elem.text else 0

            # Parse entries
            entries = []
            for entry in root.findall("atom:entry", ARXIV_NS):
                entries.append(_parse_arxiv_entry(entry))

            # Convert to unified format
            papers = [
                self._convert_to_paper_metadata(item)
                for item in entries
            ]

            return SearchResult(
                papers=papers,
                total_count=total_results,
                source=self.source_name,
                query=query
            )

        except Exception as e:
            return SearchResult(
                papers=[],
                source=self.source_name,
                query=query,
                error=str(e)
            )

    async def _get_metadata_impl(self, identifier: str) -> Optional[PaperMetadata]:
        """Implement metadata lookup using arXiv API."""
        try:
            # Clean the paper ID
            paper_id = identifier.strip()
            if paper_id.startswith("arxiv:"):
                paper_id = paper_id[6:]
            elif paper_id.startswith("10.48550/arxiv."):
                paper_id = paper_id.replace("10.48550/arxiv.", "")  # Extract bare ID from DOI format

            # Build query for specific paper
            params = {
                "id_list": paper_id
            }

            url = ARXIV_API_BASE + urllib.parse.urlencode(params)

            with urllib.request.urlopen(url) as response:
                xml_data = response.read()

            # Parse XML response
            root = ET.fromstring(xml_data)

            # Find the entry
            entry = root.find("atom:entry", ARXIV_NS)
            if entry is None:
                return None

            metadata = _parse_arxiv_entry(entry)
            return self._convert_to_paper_metadata(metadata)
        except Exception:
            return None


    async def _get_pdf_url_impl(self, identifier: str) -> Optional[str]:
        """Get PDF URL from metadata."""
        metadata = await self._get_metadata_impl(identifier)
        return metadata.pdf_url if metadata else None



