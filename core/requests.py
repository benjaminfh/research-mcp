"""
Centralized HTTP request utilities with retry logic and rate limiting.
Provides consistent error handling and retry behavior across all tools.
"""

import json
import logging
import time
import urllib.request
import urllib.error
import urllib.parse
from typing import Dict, Any, Optional, Union
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    retry_if_exception,
    before_sleep_log
)

# Configure logging
logger = logging.getLogger(__name__)

# Default configuration
DEFAULT_TIMEOUT = 30
DEFAULT_MAX_RETRIES = 3
DEFAULT_INITIAL_BACKOFF = 1.0
DEFAULT_MAX_BACKOFF = 60

# Rate limiting configuration
class RateLimiter:
    """Simple rate limiter for API requests."""

    def __init__(self, requests_per_second: float = 10):
        """
        Initialize rate limiter.

        Args:
            requests_per_second: Maximum requests per second allowed
        """
        self.min_interval = 1.0 / requests_per_second
        self.last_request_time = 0

    def wait_if_needed(self):
        """Wait if necessary to respect rate limit."""
        current_time = time.time()
        time_since_last = current_time - self.last_request_time

        if time_since_last < self.min_interval:
            sleep_time = self.min_interval - time_since_last
            time.sleep(sleep_time)

        self.last_request_time = time.time()


# Global rate limiters for different services
_rate_limiters = {}


def get_rate_limiter(service: str = "default", requests_per_second: float = 10) -> RateLimiter:
    """
    Get or create a rate limiter for a specific service.

    Args:
        service: Name of the service (e.g., "openalex", "arxiv")
        requests_per_second: Maximum requests per second

    Returns:
        RateLimiter instance for the service
    """
    if service not in _rate_limiters:
        _rate_limiters[service] = RateLimiter(requests_per_second)
    return _rate_limiters[service]


def is_retryable_http_error(exception) -> bool:
    """
    Check if an HTTP error is retryable.

    Args:
        exception: The exception to check

    Returns:
        True if the error is retryable (5xx or 429)
    """
    if isinstance(exception, urllib.error.HTTPError):
        # Retry on 5xx errors or rate limiting (429)
        return exception.code >= 500 or exception.code == 429
    return False


def make_request(
    url: str,
    data: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = DEFAULT_TIMEOUT,
    service: Optional[str] = None,
    rate_limit: Optional[float] = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff_multiplier: float = DEFAULT_INITIAL_BACKOFF
) -> bytes:
    """
    Make an HTTP request with retry logic and optional rate limiting.

    This is the low-level function that returns raw bytes.
    Use make_json_request() for JSON APIs.

    Args:
        url: The URL to request
        data: Optional POST data
        headers: Optional HTTP headers
        timeout: Request timeout in seconds
        service: Optional service name for rate limiting
        rate_limit: Optional requests per second limit
        max_retries: Maximum number of retries
        backoff_multiplier: Initial backoff multiplier for retries

    Returns:
        Raw response bytes

    Raises:
        urllib.error.HTTPError: For non-retryable HTTP errors
        urllib.error.URLError: For network errors after retries
        TimeoutError: For timeout after retries
    """
    # Apply rate limiting if configured
    if service or rate_limit:
        limiter = get_rate_limiter(
            service or "default",
            rate_limit or 10
        )
        limiter.wait_if_needed()

    # Create the retry decorator dynamically
    @retry(
        stop=stop_after_attempt(max_retries),
        wait=wait_exponential(multiplier=backoff_multiplier, min=1, max=DEFAULT_MAX_BACKOFF),
        retry=(
            retry_if_exception_type(TimeoutError) |
            retry_if_exception(lambda e: (
                isinstance(e, urllib.error.URLError) and not isinstance(e, urllib.error.HTTPError)
            )) |
            retry_if_exception(is_retryable_http_error)
        ),
        before_sleep=before_sleep_log(logger, logging.INFO)
    )
    def _make_request_with_retry():
        # Build request
        req = urllib.request.Request(url, data=data)

        # Add headers if provided
        if headers:
            for key, value in headers.items():
                req.add_header(key, value)

        # Make request
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as e:
            # Let tenacity handle retryable errors
            if is_retryable_http_error(e):
                if e.code == 429:
                    logger.warning(f"Rate limited (429) for {url}, will retry with backoff")
                else:
                    logger.warning(f"HTTP {e.code} error for {url}, will retry")
                raise
            # Don't retry client errors (4xx except 429)
            logger.error(f"Non-retryable HTTP {e.code} error for {url}")
            raise
        except (urllib.error.URLError, TimeoutError) as e:
            logger.warning(f"Network error for {url}: {e}")
            raise

    return _make_request_with_retry()


def make_json_request(
    url: str,
    data: Optional[Union[Dict, bytes]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = DEFAULT_TIMEOUT,
    service: Optional[str] = None,
    rate_limit: Optional[float] = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff_multiplier: float = DEFAULT_INITIAL_BACKOFF
) -> Dict[str, Any]:
    """
    Make an HTTP request expecting JSON response.

    Args:
        url: The URL to request
        data: Optional data (will be JSON-encoded if dict)
        headers: Optional HTTP headers
        timeout: Request timeout in seconds
        service: Optional service name for rate limiting
        rate_limit: Optional requests per second limit
        max_retries: Maximum number of retries
        backoff_multiplier: Initial backoff multiplier for retries

    Returns:
        Parsed JSON response as dictionary

    Raises:
        urllib.error.HTTPError: For non-retryable HTTP errors
        urllib.error.URLError: For network errors after retries
        json.JSONDecodeError: For invalid JSON responses
    """
    # Convert dict data to JSON bytes if needed
    if isinstance(data, dict):
        data = json.dumps(data).encode('utf-8')
        headers = headers or {}
        headers['Content-Type'] = 'application/json'

    # Make request
    response_bytes = make_request(
        url=url,
        data=data,
        headers=headers,
        timeout=timeout,
        service=service,
        rate_limit=rate_limit,
        max_retries=max_retries,
        backoff_multiplier=backoff_multiplier
    )

    # Parse JSON with retry for decode errors
    @retry(
        stop=stop_after_attempt(max_retries),
        retry=retry_if_exception_type(json.JSONDecodeError),
        before_sleep=before_sleep_log(logger, logging.WARNING)
    )
    def parse_json():
        try:
            return json.loads(response_bytes)
        except json.JSONDecodeError as e:
            logger.warning(f"Invalid JSON response from {url}: {e}")
            logger.debug(f"Response content: {response_bytes[:500]}")
            raise

    return parse_json()


def download_file(
    url: str,
    output_path: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 60,
    service: Optional[str] = None,
    rate_limit: Optional[float] = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff_multiplier: float = DEFAULT_INITIAL_BACKOFF
) -> str:
    """
    Download a file from a URL.

    Args:
        url: The URL to download
        output_path: Path where file should be saved
        headers: Optional HTTP headers
        timeout: Request timeout in seconds (default 60 for downloads)
        service: Optional service name for rate limiting
        rate_limit: Optional requests per second limit
        max_retries: Maximum number of retries
        backoff_multiplier: Initial backoff multiplier for retries

    Returns:
        Path to downloaded file

    Raises:
        urllib.error.HTTPError: For non-retryable HTTP errors
        urllib.error.URLError: For network errors after retries
    """
    # Download content
    content = make_request(
        url=url,
        headers=headers,
        timeout=timeout,
        service=service,
        rate_limit=rate_limit,
        max_retries=max_retries,
        backoff_multiplier=backoff_multiplier
    )

    # Save to file
    with open(output_path, 'wb') as f:
        f.write(content)

    logger.info(f"Downloaded {url} to {output_path}")
    return output_path


# Convenience functions for specific services
def make_openalex_request(url: str, timeout: int = 30) -> Dict[str, Any]:
    """Make a request to OpenAlex API with appropriate rate limiting."""
    return make_json_request(
        url=url,
        timeout=timeout,
        service="openalex",
        rate_limit=10  # OpenAlex allows 10 requests per second
    )


def make_arxiv_request(url: str, timeout: int = 30) -> bytes:
    """Make a request to arXiv with appropriate rate limiting."""
    return make_request(
        url=url,
        timeout=timeout,
        service="arxiv",
        rate_limit=3  # arXiv recommends 3 seconds between requests
    )


def make_unpaywall_request(url: str, timeout: int = 30) -> Dict[str, Any]:
    """Make a request to Unpaywall API."""
    return make_json_request(
        url=url,
        timeout=timeout,
        service="unpaywall",
        rate_limit=10  # Conservative rate limit
    )