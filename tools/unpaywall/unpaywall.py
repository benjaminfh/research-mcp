"""
Unpaywall tools for finding open access versions of papers
"""

import os
import time
import logging
import urllib.parse
import urllib.error
from typing import Dict, Any, Optional
from fastmcp import FastMCP
from core.requests import make_unpaywall_request
from tools.base import PaperRepositoryBase, PaperMetadata, DownloadResult, SearchResult, SourceType
from core.models.enums import PaperSource

# Simple logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("unpaywall_tools")

# Config - Unpaywall requires a real email for politeness
# They use this to contact you if there are issues with your usage.
# Without it the source is not registered at all - see is_configured() and the
# repository map in paper_fetcher_parallel, which logs the reason once at startup.
UNPAYWALL_EMAIL = os.getenv("UNPAYWALL_EMAIL")
UNPAYWALL_BASE_URL = "https://api.unpaywall.org/v2"


class UnpaywallRepository(PaperRepositoryBase):
    """
    Unpaywall repository implementation using the unified interface.

    Unpaywall specializes in finding open access versions of papers.
    It only provides metadata lookup by DOI - no search or download capabilities.
    """

    # Declare capabilities
    has_search = False           # Unpaywall doesn't have search
    has_metadata = True          # Can get OA info by DOI
    has_pdf_url = True           # Extracts PDF URLs from metadata
    has_custom_download = False  # Uses standard HTTP download
    has_citation_data = False

    @staticmethod
    def is_configured() -> bool:
        """
        Whether this source can be used at all.

        The Unpaywall API requires an email parameter, so without UNPAYWALL_EMAIL
        there is no request we can legally make. Callers use this to leave the
        source out rather than register it and fail on every lookup.
        """
        return bool(UNPAYWALL_EMAIL)

    @staticmethod
    def matches_native_identifier(identifier: str) -> bool:
        """Unpaywall's native format is DOI."""
        return PaperRepositoryBase._is_doi(identifier)

    @property
    def source_name(self) -> PaperSource:
        return PaperSource.UNPAYWALL

    @property
    def source_type(self) -> SourceType:
        return SourceType.OPEN_ACCESS

    def _validate_identifier(self, identifier: str) -> bool:
        """Unpaywall only accepts DOIs."""
        return self._is_doi(identifier)

    def _convert_to_paper_metadata(self, unpaywall_data: Dict[str, Any]) -> PaperMetadata:
        """Convert Unpaywall API response to PaperMetadata."""
        return PaperMetadata(
            identifier=unpaywall_data.get("doi"),
            title=unpaywall_data.get("title"),
            authors=[],  # Unpaywall doesn't provide author info
            abstract=None,  # Unpaywall doesn't provide abstracts
            year=unpaywall_data.get("year"),
            # venue=unpaywall_data.get("journal"),
            pdf_url=unpaywall_data.get("best_oa_url"),
            doi=unpaywall_data.get("doi"),
            source=self.source_name,
            raw_metadata=unpaywall_data
        )

    async def _get_metadata_impl(self, identifier: str) -> Optional[PaperMetadata]:
        """Implement metadata lookup using Unpaywall API."""
        # Deliberately outside the try below, which returns None on any failure.
        # Reaching here unconfigured is a wiring bug, not a lookup that missed,
        # and must not be reported as "this paper has no open access copy".
        if not UNPAYWALL_EMAIL:
            raise RuntimeError(
                "UnpaywallRepository was called without UNPAYWALL_EMAIL set. It "
                "should have been excluded from the repository map - see "
                "UnpaywallRepository.is_configured()."
            )

        try:
            # Clean DOI (remove https://doi.org/ prefix if present)
            doi = identifier
            if doi.startswith("http"):
                doi = doi.split("doi.org/")[-1]

            # Build URL with email parameter
            url = f"{UNPAYWALL_BASE_URL}/{doi}?email={urllib.parse.quote(UNPAYWALL_EMAIL)}"

            start = time.perf_counter()
            data = make_unpaywall_request(url)
            duration = time.perf_counter() - start

            if duration > 3.0:
                logger.warning(f"Unpaywall slow: {duration:.1f}s for DOI {doi}")

            # Extract key information
            result = {
                "doi": data.get("doi"),
                "title": data.get("title"),
                "year": data.get("year"),
                "journal": data.get("journal_name"),
                "publisher": data.get("publisher"),
                "is_oa": data.get("is_oa", False),
                "oa_status": data.get("oa_status"),
                "has_repository_copy": data.get("has_repository_copy", False)
            }

            # Add OA locations if available
            if data.get("best_oa_location"):
                best = data["best_oa_location"]
                result["best_oa_location"] = {
                    "url": best.get("url"),
                    "url_for_pdf": best.get("url_for_pdf"),
                    "host_type": best.get("host_type"),
                    "version": best.get("version"),
                    "license": best.get("license")
                }
                # Also add best_oa_url for backward compatibility and paper_fetcher
                result["best_oa_url"] = best.get("url_for_pdf") or best.get("url")

            # Add all OA locations
            if data.get("oa_locations"):
                result["oa_locations"] = [
                    {
                        "url": loc.get("url"),
                        "url_for_pdf": loc.get("url_for_pdf"),
                        "host_type": loc.get("host_type"),
                        "version": loc.get("version")
                    }
                    for loc in data["oa_locations"][:5]  # Limit to first 5
                ]

            return self._convert_to_paper_metadata(result)

        except urllib.error.HTTPError as e:
            if e.code == 404:
                logger.debug(f"DOI '{identifier}' not found in Unpaywall")
                return None
            logger.error(f"HTTP {e.code}: {e.reason}")
            return None
        except Exception as e:
            logger.error(f"Unpaywall metadata fetch failed for {identifier}: {e}")
            return None

    async def _get_pdf_url_impl(self, identifier: str) -> Optional[str]:
        """Get PDF URL from metadata."""
        metadata = await self._get_metadata_impl(identifier)
        return metadata.pdf_url if metadata else None



