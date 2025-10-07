"""
OpenAlex tools for searching academic papers
OpenAlex is a free, open catalog of scholarly papers, authors, institutions, and more
"""

import os
import logging
import time
import traceback
import urllib.parse
import urllib.error
import json
from typing import Dict, Any, Optional
from fastmcp import FastMCP
from core.requests import make_openalex_request
from tools.base import PaperRepositoryBase, PaperMetadata, DownloadResult, SearchResult, SourceType
from core.models.enums import PaperSource

# Simple logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("openalex_tools")

# Config
OPENALEX_BASE_URL = "https://api.openalex.org"
OPENALEX_EMAIL = os.getenv("OPENALEX_EMAIL")  # Optional but polite
if not OPENALEX_EMAIL:
    logger.warning("OPENALEX_EMAIL not configured - set in .env for polite API access")


class OpenAlexRepository(PaperRepositoryBase):
    """
    OpenAlex repository implementation using the unified interface.

    OpenAlex is a free, comprehensive catalog of scholarly papers with 250M+ works.
    It provides search, metadata, and PDF URLs but not direct downloads.
    """

    # Declare capabilities
    has_search = True
    has_metadata = True
    has_pdf_url = True           # Extracts PDF URLs from metadata
    has_custom_download = False  # Uses standard HTTP download
    has_citation_data = True

    @property
    def source_name(self) -> PaperSource:
        return PaperSource.OPENALEX

    @property
    def source_type(self) -> SourceType:
        return SourceType.OPEN_ACCESS

    # @staticmethod
    # def extract_paper_identifier(paper: PaperMetadata) -> Optional[str]:
    #     """Extract identifier from OpenAlex paper result (DOI preferred, then OpenAlex ID)."""
    #     doi = paper.doi
    #     if doi:
    #         return OpenAlexRepository._clean_doi(doi)
    #     # Fallback to OpenAlex ID (no default - returns None if missing)
    #     openalex_id = paper.get("id")
    #     if openalex_id:
    #         return openalex_id.replace("https://openalex.org/", "")
    #     return None

    @staticmethod
    def matches_native_identifier(identifier: str) -> bool:
        """Check if identifier is an OpenAlex ID."""
        return identifier.startswith("https://openalex.org/W")

    def _convert_to_paper_metadata(self, openalex_data: Dict[str, Any]) -> PaperMetadata:
        """Convert OpenAlex API response to PaperMetadata."""
        # Extract author names
        authors = []
        for author_data in openalex_data.get("authors", []):
            if isinstance(author_data, dict) and author_data.get("name"):
                authors.append(author_data["name"])
            elif isinstance(author_data, str):
                authors.append(author_data)

        # Prefer DOI (cleaned), fallback to OpenAlex ID (no default - let it fail)
        doi = openalex_data.get("doi")
        if doi:
            identifier = self._clean_doi(doi)
        else:
            identifier = openalex_data["id"]
            logger.warning(f"OpenAlex paper {identifier} has no DOI, using ID as identifier")

        # Clean DOI field too
        clean_doi = self._clean_doi(doi) if doi else None

        return PaperMetadata(
            identifier=identifier,
            title=openalex_data.get("title"),
            authors=authors,
            abstract=openalex_data.get("abstract"),
            year=openalex_data.get("year"),
            # venue="venue is a troublesome field to parse",
            pdf_url=openalex_data.get("pdf_url"),
            doi=clean_doi,
            openalex_id=openalex_data.get("id"),  # this seemed overly complicated before
            citation_count=openalex_data.get("cited_by_count", 0),
            source=self.source_name,
            raw_metadata=openalex_data
        )

    async def _search_impl(self, query: str, limit: int, **kwargs) -> SearchResult:
        """Implement search using existing OpenAlex.search method."""
        # Extract OpenAlex-specific filters
        filter_params = {}
        if "year" in kwargs:
            year = kwargs["year"]
            if "-" in year:
                filter_params["publication_year"] = year
            elif year.startswith(">"):
                filter_params["from_publication_date"] = f"{year[1:]}-01-01"
            elif year.startswith("<"):
                filter_params["to_publication_date"] = f"{year[1:]}-12-31"
            else:
                filter_params["publication_year"] = year

        if "open_access" in kwargs and kwargs["open_access"] is not None:
            filter_params["is_oa"] = "true" if kwargs["open_access"] else "false"

        if "min_citations" in kwargs:
            filter_params["cited_by_count"] = f">{kwargs['min_citations']}"

        try:
            # Implement OpenAlex search logic directly (from old working implementation)
            # Cap limit at 100
            limit = min(limit, 100)

            # Build query parameters
            params = {
                "search": query,
                "per_page": str(limit),
                "mailto": OPENALEX_EMAIL  # Polite to include email
            }

            # Add filters if provided
            if filter_params:
                filters = []
                for key, value in filter_params.items():
                    filters.append(f"{key}:{value}")
                if filters:
                    params["filter"] = ",".join(filters)

            # Build URL
            url = f"{OPENALEX_BASE_URL}/works?" + urllib.parse.urlencode(params)

            start_time = time.perf_counter()
            data = make_openalex_request(url)
            duration = time.perf_counter() - start_time

            if duration > 3.0:
                logger.warning(f"OpenAlex search slow: {duration:.1f}s for query '{query[:50]}'")

            # Extract and format results (adapted from old implementation)
            result = {
                "total": data.get("meta", {}).get("count", 0),
                "items": []
            }

            for work in data.get("results", []):
                # Extract paper info
                paper = {
                    "id": work.get("id"),
                    "doi": work.get("doi"),
                    "title": work.get("title"),
                    "year": work.get("publication_year"),
                    "cited_by_count": work.get("cited_by_count", 0),
                    "open_access": work.get("open_access", {}).get("is_oa", False)
                }

                # Add authors
                authors = []
                for authorship in work.get("authorships", [])[:5]:  # Limit to 5 authors
                    author = authorship.get("author", {})
                    authors.append({
                        "name": author.get("display_name"),
                        "id": author.get("id")
                    })
                paper["authors"] = authors

                # # Add venue/journal
                # if work.get("primary_location"):
                #     loc = work["primary_location"]
                #     source = loc.get("source") or {}
                #     paper["venue"] = source.get("display_name") if source else None
                #     paper["pdf_url"] = work.get("open_access", {}).get("oa_url")

                # Add abstract if available
                if work.get("abstract"):
                    paper["abstract"] = work["abstract"][:500]  # Truncate long abstracts

                result["items"].append(paper)

            # Convert to unified format
            papers = [
                self._convert_to_paper_metadata(item)
                for item in result.get("items", [])
            ]

            return SearchResult(
                papers=papers,
                total_count=result.get("total"),
                source=self.source_name,
                query=query
            )

        except urllib.error.HTTPError as e:
            return SearchResult(
                papers=[],
                source=self.source_name,
                query=query,
                error=f"HTTP {e.code}: {e.reason}"
            )
        except Exception as e:
            return SearchResult(
                papers=[],
                source=self.source_name,
                query=query,
                error=str(e)
            )

    async def _get_metadata_impl(self, identifier: str) -> Optional[PaperMetadata]:
        """Implement metadata lookup using OpenAlex API directly."""
        try:
            # Handle DOI format
            openalex_id = identifier
            if identifier.startswith("10."):
                openalex_id = f"https://doi.org/{identifier}"

            url = f"{OPENALEX_BASE_URL}/works/{openalex_id}?mailto={OPENALEX_EMAIL}"

            start_time = time.perf_counter()
            work = make_openalex_request(url)
            duration = time.perf_counter() - start_time

            if duration > 3.0:
                logger.warning(f"OpenAlex fetch slow: {duration:.1f}s for ID {identifier}")

            if not work:
                logger.warning(f"OpenAlex fetch failed for ID {identifier}")
                return None

            # print(json.dumps(work, indent=4))

            # Format detailed paper info (adapted from old implementation)
            result = {
                "id": work.get("id"),
                "doi": work.get("doi"),
                "title": work.get("title"),
                "year": work.get("publication_year"),
                "type": work.get("type"),
                "cited_by_count": work.get("cited_by_count", 0),
                "references_count": len(work.get("referenced_works") or []),
                "open_access": (work.get("open_access") or {}).get("is_oa", False),
                "pdf_url": (work.get("open_access") or {}).get("oa_url"),
                "abstract": work.get("abstract")
            }

            # Add detailed author info
            authors = []
            for authorship in work.get("authorships") or []:
                author_info = authorship.get("author") or {}
                authors.append({
                    "name": author_info.get("display_name"),
                    "id": author_info.get("id"),
                    "orcid": author_info.get("orcid"),
                    "institutions": [
                        inst.get("display_name")
                        for inst in (authorship.get("institutions") or [])
                    ]
                })
            result["authors"] = authors

            # # Add venue/journal info
            # if work.get("primary_location"):
            #     loc = work["primary_location"]
            #     source = loc.get("source") or {}
            #     result["venue"] = {
            #         "name": source.get("display_name"),
            #         "type": source.get("type"),
            #         "issn": source.get("issn_l")
            #     }

            # Add concepts/topics
            result["topics"] = [
                {"name": topic.get("display_name"), "score": topic.get("score")}
                for topic in work.get("topics", [])[:5]
            ]

            return self._convert_to_paper_metadata(result)

        except urllib.error.HTTPError as e:
            if e.code == 404:
                logger.debug(f"Paper '{identifier}' not found in OpenAlex")
                return None
            logger.error(f"HTTP {e.code}: {e.reason}")
            return None
        except Exception as e:
            logger.error(f"OpenAlex metadata fetch failed for {identifier}: {e}")
            logger.error(traceback.format_exc())
            return None

    async def _get_pdf_url_impl(self, identifier: str) -> Optional[str]:
        """Get PDF URL from metadata."""
        metadata = await self._get_metadata_impl(identifier)
        return metadata.pdf_url if metadata else None


