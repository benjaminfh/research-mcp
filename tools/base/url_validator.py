"""
URL validation utilities for checking if PDFs are actually accessible.
"""

import logging
import urllib.request
import urllib.error
from typing import Tuple, Optional
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

# Common academic user agents to try
USER_AGENTS = [
    "Mozilla/5.0 (compatible; Academic Research Tool)",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36",
]


def validate_pdf_url(url: str, timeout: int = 5) -> Tuple[bool, Optional[str]]:
    """
    Validate if a URL actually points to an accessible PDF.

    Uses HEAD request first for efficiency, falls back to GET with
    range request if needed.

    Args:
        url: URL to validate
        timeout: Request timeout in seconds

    Returns:
        Tuple of (is_valid, error_message)
        - is_valid: True if URL points to accessible PDF
        - error_message: Description of why URL is invalid (if not valid)
    """

    # Quick validation of URL format
    try:
        parsed = urlparse(url)
        if not parsed.scheme or not parsed.netloc:
            return False, "Invalid URL format"
    except Exception:
        return False, "Invalid URL format"

    # Try different user agents
    for user_agent in USER_AGENTS:
        try:
            # First try HEAD request (more efficient)
            req = urllib.request.Request(url, method='HEAD')
            req.add_header('User-Agent', user_agent)
            req.add_header('Accept', 'application/pdf, */*')

            with urllib.request.urlopen(req, timeout=timeout) as response:
                status = response.getcode()
                content_type = response.headers.get('Content-Type', '').lower()

                # Check if response indicates PDF
                if status == 200:
                    if 'application/pdf' in content_type:
                        logger.debug(f"URL validated as PDF via HEAD: {url}")
                        return True, None
                    elif 'text/html' in content_type:
                        # Definitely not a PDF
                        return False, "URL returns HTML, not PDF"
                    else:
                        # Uncertain, try GET with range
                        pass
                elif status in [301, 302, 303, 307, 308]:
                    # Redirect - urllib should follow automatically
                    pass
                else:
                    return False, f"HTTP {status}"

        except urllib.error.HTTPError as e:
            if e.code == 405:
                # Method not allowed, try GET with range
                pass
            elif e.code == 403:
                # Try next user agent
                continue
            else:
                return False, f"HTTP {e.code}: {e.reason}"
        except urllib.error.URLError as e:
            return False, f"URL error: {str(e)}"
        except Exception as e:
            logger.debug(f"HEAD request failed: {e}, trying GET with range")

        # If HEAD didn't work or was inconclusive, try GET with Range header
        # to fetch only first few bytes
        try:
            req = urllib.request.Request(url)
            req.add_header('User-Agent', user_agent)
            req.add_header('Accept', 'application/pdf, */*')
            req.add_header('Range', 'bytes=0-1024')  # Only fetch first 1KB

            with urllib.request.urlopen(req, timeout=timeout) as response:
                status = response.getcode()

                # Read first few bytes to check PDF magic number
                data = response.read(1024)

                # PDF files start with %PDF
                if data[:4] == b'%PDF':
                    logger.debug(f"URL validated as PDF via GET range: {url}")
                    return True, None
                elif b'<!DOCTYPE' in data or b'<html' in data.lower():
                    return False, "URL returns HTML, not PDF"
                else:
                    # Check content-type as fallback
                    content_type = response.headers.get('Content-Type', '').lower()
                    if 'application/pdf' in content_type:
                        return True, None
                    else:
                        return False, f"Not a PDF (content-type: {content_type})"

        except urllib.error.HTTPError as e:
            if e.code == 403 and user_agent != USER_AGENTS[-1]:
                # Try next user agent if not the last one
                continue
            return False, f"HTTP {e.code}: {e.reason}"
        except Exception as e:
            if user_agent == USER_AGENTS[-1]:
                # Last user agent, give up
                return False, f"Validation failed: {str(e)}"
            # Try next user agent
            continue

    # All user agents failed
    return False, "Access forbidden or blocked"


def is_likely_pdf_url(url: str) -> bool:
    """
    Quick heuristic check if URL is likely to be a direct PDF link.
    Does NOT validate accessibility, just checks URL patterns.

    Args:
        url: URL to check

    Returns:
        True if URL appears to be a direct PDF link
    """
    if not url:
        return False

    url_lower = url.lower()

    # Common PDF URL patterns
    pdf_patterns = [
        '.pdf',  # Direct .pdf extension
        '/pdf/',  # PDF in path
        'format=pdf',  # Format parameter
        'type=pdf',  # Type parameter
        '/arxiv.org/pdf/',  # ArXiv PDFs
        '/pmc/articles/',  # PubMed Central
        'download=true',  # Download parameter
        '/pdf?',  # PDF with query parameters (e.g., MDPI)
    ]

    # Patterns that indicate it's NOT a direct PDF
    non_pdf_patterns = [
        '/abstract/',
        '/full/',
        '/html/',
        '.html',
        '.htm',
        '/view/',
        '/summary/',
    ]

    # Check negative patterns first
    for pattern in non_pdf_patterns:
        if pattern in url_lower:
            return False

    # Check positive patterns
    for pattern in pdf_patterns:
        if pattern in url_lower:
            return True

    return False