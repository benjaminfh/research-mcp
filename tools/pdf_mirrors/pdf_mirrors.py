"""PDF mirror tools for accessing research papers via DOI."""

import os
import re
import asyncio
from pathlib import Path
from typing import List, Optional, Tuple
import logging
from dotenv import load_dotenv
import aiohttp

import sys
sys.path.append(str(Path(__file__).parent.parent.parent))
sys.path.append(str(Path(__file__).parent.parent))
from base import PaperRepositoryBase, SourceType
from core.models.enums import PaperSource

logger = logging.getLogger(__name__)


# Load environment variables from project root
project_root = Path(__file__).parent.parent.parent
load_dotenv(dotenv_path=project_root / '.env')


def _extract_pdf_url_from_html(html_content: bytes, base_url: str) -> Optional[str]:
    """
    Extract embedded PDF URL from mirror HTML response.

    Args:
        html_content: HTML page content
        base_url: Base URL of the mirror

    Returns:
        Absolute PDF URL if found, None otherwise
    """
    # Look for PDF URL in embed/iframe src or any href ending in .pdf
    pdf_pattern = rb'(?:src|href)=["\']([^"\']+\.pdf[^"\']*)["\']'
    matches = re.findall(pdf_pattern, html_content, re.IGNORECASE)

    if not matches:
        return None

    pdf_url = matches[0].decode('utf-8')

    # Unescape any escaped slashes
    pdf_url = pdf_url.replace(r'\/', '/')

    # Remove any fragment identifier for cleaner download
    if '#' in pdf_url:
        pdf_url = pdf_url.split('#')[0]

    # Make sure it's an absolute URL
    if not pdf_url.startswith('http'):
        if pdf_url.startswith('//'):
            pdf_url = 'https:' + pdf_url
        else:
            pdf_url = base_url.rstrip('/') + '/' + pdf_url.lstrip('/')

    return pdf_url


async def _extract_pdf_url_from_mirror_async(
    session: 'aiohttp.ClientSession',
    mirror: str,
    identifier: str,
    timeout: int = 30
) -> Optional[Tuple[str, str]]:
    """
    Async version: Extract PDF URL from a single PDF mirror.

    Args:
        session: aiohttp ClientSession
        mirror: Mirror URL
        identifier: Identifier of the paper
        timeout: Request timeout

    Returns:
        Tuple of (pdf_url, mirror) if found, None otherwise
    """

    mirror_url = mirror.rstrip("/")
    paper_url = f"{mirror_url}/{identifier}"

    logger.info(f"Checking PDF mirror (async): {mirror_url}")

    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }

        async with session.get(
            paper_url,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=timeout)
        ) as response:
            if response.status == 404:
                logger.info(f"Paper not found on {mirror} (404)")
                return None

            if response.status != 200:
                logger.warning(f"Mirror {mirror} returned status {response.status}")
                return None

            # Read content
            content = await response.read()

            # Check if we got a PDF directly
            if content.startswith(b'%PDF'):
                # Direct PDF URL
                return (paper_url, mirror)

            # Check if it's HTML with embedded PDF
            if b'<html' in content[:1000].lower() or b'<!doctype' in content[:1000].lower():
                pdf_url = _extract_pdf_url_from_html(content, mirror_url)
                if pdf_url:
                    logger.info(f"Found embedded PDF URL from {mirror}: {pdf_url}")
                    return (pdf_url, mirror)
                else:
                    # HTML without PDF means paper not available
                    logger.info(f"Paper not available on {mirror}")
                    return None

    except asyncio.TimeoutError:
        logger.warning(f"Timeout checking {mirror}")
        return None
    except Exception as e:
        logger.warning(f"Error checking {mirror}: {e}")
        return None

    return None


def get_pdf_mirrors() -> List[str]:
    """
    Get PDF mirrors from environment variable.

    Returns:
        List of mirror URLs from MIRROR_URLS env var
    """

    mirrors_env = os.environ.get("MIRROR_URLS", "")

    if mirrors_env:
        # Parse comma-separated list of mirrors, normalizing URLs
        mirrors = [m.strip().rstrip('/') for m in mirrors_env.split(",") if m.strip()]
        if mirrors:
            return mirrors

    # No default mirrors - MUST be configured via environment
    # These change too frequently to hardcode
    logger.warning("No MIRROR_URLS configured in environment")
    return []


class PDFMirrorsRepository(PaperRepositoryBase):
    """
    PDF mirrors repository implementation using the unified interface.

    PDF mirrors specializes in downloading papers via DOI.
    It only provides download capability - no search or metadata features.
    """

    # Declare capabilities
    has_search = False           # PDF mirrors doesn't have search
    has_metadata = False         # PDF mirrors doesn't provide metadata
    has_pdf_url = True           # PDF mirrors can extract PDF URLs from mirror pages
    has_custom_download = False  # Use base class _common_download() flow
    has_citation_data = False

    @property
    def source_name(self) -> PaperSource:
        return PaperSource.PDF_MIRROR

    @property
    def source_type(self) -> SourceType:
        return SourceType.MIRROR

    @staticmethod
    def matches_native_identifier(identifier: str) -> bool:
        """
        Check if identifier is a DOI that PDF mirrors can handle.
        PDF mirrors accept any DOI format.
        """
        # DOI pattern: 10.xxxx/yyyy
        return identifier.startswith("10.") and "/" in identifier

    async def _get_pdf_url_impl(self, identifier: str) -> Optional[str]:
        """Get PDF URL by checking mirrors concurrently."""

        # Get mirrors to try
        mirrors = get_pdf_mirrors()
        if not mirrors:
            logger.warning("No PDF mirrors configured")
            return None

        # Check all mirrors concurrently
        async with aiohttp.ClientSession() as session:
            tasks = []
            for mirror in mirrors:
                tasks.append(_extract_pdf_url_from_mirror_async(
                    session, mirror, identifier, timeout=10
                ))

            results = await asyncio.gather(*tasks, return_exceptions=True)

            # Return first working PDF URL
            for result in results:
                if result and not isinstance(result, Exception):
                    pdf_url, mirror = result
                    logger.info(f"Found PDF URL from {mirror}: {pdf_url}")
                    return pdf_url

        logger.info(f"No PDF mirrors have {identifier}")
        return None



