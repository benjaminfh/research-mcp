"""
Base class for paper repository implementations with explicit capability declaration.

This provides a unified interface for all paper sources (ArXiv, OpenAlex, PDF Mirrors, etc.)
while being transparent about what each source can and cannot do.

Usage Pattern:
1. Check capability flags before calling methods: `if repo.has_search:`
2. Methods raise NotImplementedError for unsupported operations
3. Use standardized return types (PaperMetadata, DownloadResult, SearchResult)
"""

from abc import ABC, abstractmethod
from typing import ClassVar, Optional, List
from .dto import PaperMetadata, DownloadResult, SearchResult
from core.models.enums import SourceType, PaperSource
import aiohttp
import aiofiles
import os
from pathlib import Path
from tools.common_security import get_safe_download_path
from tools.base.url_validator import is_likely_pdf_url, validate_pdf_url


class PaperRepositoryBase(ABC):
    """
    Base class for all academic paper repositories.

    Each repository declares its capabilities via class variables and implements
    only the methods it supports. Unsupported methods raise NotImplementedError
    with clear error messages.

    Capability Flags:
    - has_search: Can search for papers by query
    - has_metadata: Can fetch metadata for specific papers
    - has_pdf_url: Can extract/provide PDF URLs from metadata
    - has_custom_download: Has special download logic (mirrors, authentication)
    - has_citation_data: Provides citation counts and networks
    """

    # Capability flags - subclasses set these to True for supported operations
    has_search: ClassVar[bool] = False
    has_metadata: ClassVar[bool] = False
    has_pdf_url: ClassVar[bool] = False           # Can extract/provide PDF URLs
    has_custom_download: ClassVar[bool] = False   # Has special download logic (e.g. PDF Mirrors)
    has_citation_data: ClassVar[bool] = False

    @staticmethod
    def _clean_doi(identifier: str) -> str:
        """
        Strip URL prefixes from DOI to get bare format.

        Converts URLs like https://doi.org/10.1038/nature12373
        to bare DOI format: 10.1038/nature12373

        Args:
            identifier: DOI in URL or bare format

        Returns:
            Clean DOI in bare format
        """
        if identifier.startswith("https://doi.org/"):
            return identifier.replace("https://doi.org/", "")
        elif identifier.startswith("http://dx.doi.org/"):
            return identifier.replace("http://dx.doi.org/", "")
        return identifier

    @staticmethod
    def _is_doi(identifier: str) -> bool:
        """Check if identifier is a DOI (10.xxxx/yyyy format)."""
        return identifier.startswith("10.") and "/" in identifier

    def _validate_identifier(self, identifier: str) -> bool:
        """
        Validate that identifier is appropriate for this repository.
        Override in subclasses to enforce repository-specific requirements.

        Args:
            identifier: The identifier to validate

        Returns:
            True if identifier is valid for this repo, False otherwise
        """
        return True  # Base implementation accepts all (permissive default)

    @staticmethod
    def matches_native_identifier(identifier: str) -> bool:
        """
        Check if identifier matches this repository's native format.
        Override in subclasses that have native identifier types.

        Args:
            identifier: The identifier to check

        Returns:
            True if this repo can natively handle this identifier
        """
        return False  # Base implementation - no native format

    @property
    @abstractmethod
    def source_name(self) -> PaperSource:
        """Canonical source identifier using enum."""
        pass

    @property
    @abstractmethod
    def source_type(self) -> SourceType:
        """Type of this source (preprint, open_access, etc.)."""
        pass

    async def search_async(self, query: str, limit: int = 10, **kwargs) -> SearchResult:
        """
        Search for papers matching the query.

        Args:
            query: Search query string
            limit: Maximum number of results to return
            **kwargs: Source-specific search parameters

        Returns:
            SearchResult with list of papers found

        Raises:
            NotImplementedError: If this source doesn't support search
        """
        if not self.has_search:
            raise NotImplementedError(
                f"{self.source_name} does not support search. "
                f"Use a search-capable source like OpenAlex or ArXiv."
            )
        return await self._search_impl(query, limit, **kwargs)

    async def get_metadata_async(self, identifier: str) -> Optional[PaperMetadata]:
        """
        Get metadata for a specific paper.

        Args:
            identifier: Paper identifier (DOI, ArXiv ID, etc.)

        Returns:
            PaperMetadata object or None if not found

        Raises:
            NotImplementedError: If this source doesn't support metadata lookup
        """
        if not self.has_metadata:
            raise NotImplementedError(
                f"{self.source_name} does not support metadata lookup. "
                f"Use a metadata source like OpenAlex or ArXiv."
            )

        # Validate identifier before processing
        if not self._validate_identifier(identifier):
            return None

        return await self._get_metadata_impl(identifier)

    async def download_pdf_async(self, identifier: str, output_path: Optional[str] = None) -> DownloadResult:
        """
        Download PDF for the given paper.

        This method handles the complete download flow:
        1. Get PDF URL (if has_pdf_url=True)
        2. Download using custom logic (if has_custom_download=True) or common downloader

        Args:
            identifier: Paper identifier (DOI, ArXiv ID, etc.)
            output_path: Optional custom download path

        Returns:
            DownloadResult with success status and file path

        Raises:
            NotImplementedError: If this source doesn't support PDF downloads
        """
        if not (self.has_pdf_url or self.has_custom_download):
            raise NotImplementedError(
                f"{self.source_name} does not support PDF downloads. "
                f"Use a download source like ArXiv or PDF Mirrors."
            )

        if self.has_custom_download:
            # Sources like PDF Mirrors that handle URL extraction + download internally
            return await self._download_pdf_impl(identifier, output_path)
        else:
            # Standard flow: get URL then download
            pdf_url = await self.get_pdf_url_async(identifier)
            if not pdf_url:
                return DownloadResult(
                    success=False,
                    error="No PDF URL available for this paper",
                    source=self.source_name
                )
            return await self._common_download(pdf_url, identifier, output_path)

    async def get_pdf_url_async(self, identifier: str) -> Optional[str]:
        """
        Get direct PDF URL if available (without downloading).

        Args:
            identifier: Paper identifier

        Returns:
            PDF URL string or None if not available

        Raises:
            NotImplementedError: If this source doesn't provide PDF URLs
        """
        if not self.has_pdf_url:
            raise NotImplementedError(
                f"{self.source_name} does not provide PDF URLs. "
                f"Use a source like ArXiv, OpenAlex, or Unpaywall."
            )

        # Validate identifier before processing
        if not self._validate_identifier(identifier):
            return None

        return await self._get_pdf_url_impl(identifier)

    async def check_pdf_availability_async(self, identifier: str, timeout: int = 3) -> Optional[str]:
        """
        Check if PDF is actually accessible and return validated URL.

        This combines get_pdf_url_async() + actual HTTP validation to ensure
        the URL is not just present but actually works.

        Args:
            identifier: Paper identifier
            timeout: Validation timeout in seconds (default 3 for fast checks)

        Returns:
            Valid PDF URL if accessible, None if not available or inaccessible

        Raises:
            NotImplementedError: If this source doesn't provide PDF URLs
        """
        if not self.has_pdf_url:
            raise NotImplementedError(
                f"{self.source_name} does not provide PDF URLs for validation."
            )

        # Validate identifier before processing
        if not self._validate_identifier(identifier):
            return None

        # Get URL from repository metadata
        pdf_url = await self.get_pdf_url_async(identifier)
        if not pdf_url:
            return None

        # Quick heuristic check first
        if not is_likely_pdf_url(pdf_url):
            return None

        # Validate actual accessibility
        is_valid, error = validate_pdf_url(pdf_url, timeout=timeout)
        if is_valid:
            return pdf_url
        else:
            import logging
            logger = logging.getLogger(__name__)
            logger.debug(f"{self.source_name} PDF validation failed for {identifier}: {error}")
            return None

    # Protected implementation methods - subclasses override these

    async def _search_impl(self, query: str, limit: int, **kwargs) -> SearchResult:
        """Implementation of search - override in subclasses that support search."""
        raise NotImplementedError("Subclass must implement _search_impl")

    async def _get_metadata_impl(self, identifier: str) -> Optional[PaperMetadata]:
        """Implementation of metadata lookup - override in subclasses that support metadata."""
        raise NotImplementedError("Subclass must implement _get_metadata_impl")

    async def _download_pdf_impl(self, identifier: str, output_path: Optional[str]) -> DownloadResult:
        """Implementation of PDF download - override in subclasses that support downloads."""
        raise NotImplementedError("Subclass must implement _download_pdf_impl")

    async def _get_pdf_url_impl(self, identifier: str) -> Optional[str]:
        """Implementation of PDF URL lookup - override in subclasses that provide URLs."""
        # Default implementation tries to get from metadata
        if self.has_metadata:
            metadata = await self._get_metadata_impl(identifier)
            return metadata.pdf_url if metadata else None
        raise NotImplementedError("Subclass must implement _get_pdf_url_impl")

    async def _common_download(self, pdf_url: str, identifier: str, output_path: Optional[str] = None) -> DownloadResult:
        """
        Common HTTP download implementation for standard sources.

        Used by sources that provide URLs but don't need custom download logic.
        """

        try:
            # Generate output path if not provided
            if not output_path:
                # Use source-specific path generation
                safe_id = identifier.replace("/", "_").replace(":", "_").replace(".", "_")
                output_path = get_safe_download_path(f"{safe_id}.pdf", f"papers/{self.source_name.value}")

            # Ensure output directory exists
            Path(output_path).parent.mkdir(parents=True, exist_ok=True)

            # Download the PDF
            # Set proper headers to identify as research tool (required by arXiv)
            headers = {
                'User-Agent': 'Mozilla/5.0 (compatible; Research Paper Fetcher/1.0)',
                'Accept': 'application/pdf'
            }

            async with aiohttp.ClientSession(headers=headers) as session:
                async with session.get(pdf_url) as response:
                    if response.status != 200:
                        return DownloadResult(
                            success=False,
                            error=f"HTTP {response.status}: {response.reason}",
                            source=self.source_name
                        )

                    # Check if content is actually a PDF
                    content_type = response.headers.get('content-type', '')
                    if 'pdf' not in content_type.lower():
                        # Still try to download - some servers return wrong content-type
                        pass

                    # Stream download to file
                    async with aiofiles.open(output_path, 'wb') as f:
                        async for chunk in response.content.iter_chunked(8192):
                            await f.write(chunk)

            # Verify the download
            if not os.path.exists(output_path):
                return DownloadResult(
                    success=False,
                    error="Download failed - file not created",
                    source=self.source_name
                )

            file_size = os.path.getsize(output_path)
            if file_size == 0:
                return DownloadResult(
                    success=False,
                    error="Download failed - empty file",
                    source=self.source_name
                )

            file_size_mb = file_size / (1024 * 1024)

            return DownloadResult(
                success=True,
                local_path=str(output_path),
                source=self.source_name,
                file_size_mb=file_size_mb
            )

        except Exception as e:
            return DownloadResult(
                success=False,
                error=f"Download failed: {str(e)}",
                source=self.source_name
            )


    def capabilities_summary(self) -> str:
        """Return a human-readable summary of this repository's capabilities."""
        capabilities = []
        if self.has_search:
            capabilities.append("search")
        if self.has_metadata:
            capabilities.append("metadata")
        if self.has_pdf_url:
            capabilities.append("pdf_urls")
        if self.has_custom_download:
            capabilities.append("custom_download")
        if self.has_citation_data:
            capabilities.append("citations")

        if not capabilities:
            capabilities = ["none"]

        return f"{self.source_name} ({self.source_type.value}): {', '.join(capabilities)}"