"""
All enums used throughout the research MCP system.

Centralized location for all status, type, and source enumerations
to avoid circular dependencies and provide single source of truth.
"""

from enum import Enum


class PaperStatus(str, Enum):
    """Overall paper status in our system"""
    # Ultimate states
    DOI_NOT_FOUND = "identifier_not_found"     # Never stored in DB - returned immediately for invalid identifiers
    NO_PDF_ACCESS = "paper_exists_but_pdf_not_accessible"
    METADATA_AVAILABLE = "paper_metadata_available_but_pdf_not_accessible"
    DOWNLOAD_FAILED = "pdf_download_attempted_but_failed"

    # Transient states
    PDF_DOWNLOADED = "pdf_successfully_downloaded_awaiting_text_extraction"
    QUEUED = "pdf_queued_for_processing_into_markdown"
    PROCESSING = "currently_processing_pdf_to_markdown"
    COMPLETED = "paper_fully_processed_with_markdown_content_available"
    ERROR = "pdf_processing_failed_check_error_message_for_details"


class PaperSource(str, Enum):
    """Where we obtained the paper from"""
    OPENALEX = "openalex"
    UNPAYWALL = "unpaywall"
    ARXIV = "arxiv"
    PDF_MIRROR = "pdf_mirror"
    LOCAL_CACHE = "local_cache"


class JobStatus(str, Enum):
    """Status of individual processing jobs"""
    QUEUED = "queued"           # Job submitted and waiting for worker
    PROCESSING = "processing"   # Job currently being processed by worker
    COMPLETED = "completed"     # Job finished successfully
    FAILED = "failed"          # Job failed with error
    CANCELLED = "cancelled"     # Job cancelled before completion


class JobType(str, Enum):
    """Type of processing job - determines which queue it goes to"""
    FAST_TEXT = "fast"         # Fast queue: text extraction only
    RICH_CONTENT = "rich"      # Rich queue: AI formula enrichment + figures
    MOCK_PROCESSING = "mock"   # Mock queue: for testing genericity


class SourceType(Enum):
    """Types of paper sources."""
    OPEN_ACCESS = "open_access"      # OpenAlex, Unpaywall
    PREPRINT = "preprint"            # ArXiv
    SEARCH_ENGINE = "search_engine"  # Semantic Scholar
    MIRROR = "mirror"                # PDF Mirrors