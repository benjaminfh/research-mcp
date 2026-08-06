"""
Paper domain models.

Core business entities for the academic paper domain including
Paper, Author, and processing-related models.
"""

from typing import Optional, List, Dict, Any
from datetime import datetime, timezone
from pathlib import Path
from sqlmodel import SQLModel, Field, JSON, Column
from pydantic import BaseModel, field_validator, ConfigDict, model_validator

from .enums import PaperStatus, PaperSource
from .identifiers import normalize_doi, is_doi
from ..db.serializers import PydanticType


class Author(BaseModel):
    """Author information"""
    name: str
    orcid: Optional[str] = None
    affiliation: Optional[str] = None

    def __str__(self) -> str:
        return self.name


class ProcessedVersion(BaseModel):
    """Represents a single processed version of a paper."""
    processor_name: str  # "fast" or "rich"
    content: Optional[str] = None  # The actual markdown content
    markdown_path: Optional[str] = None  # Path to the markdown file for this version
    timestamp: datetime


class PaperProcessingDiagnostics(BaseModel):
    """Paper-specific processing diagnostics."""
    title_match_score: Optional[float] = None      # Title similarity score (0.0-1.0)
    title_verification_failed: Optional[bool] = None  # True if title mismatch detected
    extracted_title: Optional[str] = None          # Title extracted from PDF


class Paper(SQLModel, table=True):
    __tablename__ = "papers"
    """Complete paper representation - single source of truth"""

    # Identifiers
    identifier: str = Field(primary_key=True)  # Primary ID (DOI, arXiv ID, or OpenAlex ID)
    doi: Optional[str] = None
    arxiv_id: Optional[str] = None
    openalex_id: Optional[str] = None

    # Metadata
    title: Optional[str] = None
    abstract: Optional[str] = None
    authors: List[Author] = Field(default_factory=list, sa_column=Column(PydanticType(Author)))
    year: Optional[int] = None
    venue: Optional[str] = None
    citations_count: int = 0

    # Full metadata from source (OpenAlex, arXiv, etc.)
    raw_metadata: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(JSON))

    # File paths
    pdf_path: Optional[str] = None
    pdf_url: Optional[str] = None

    # Source and status
    source: Optional[PaperSource] = None
    status: PaperStatus = PaperStatus.DOI_NOT_FOUND

    # Content - versioned list to support multiple processor outputs (fast/rich)
    # BUG FIX: Use PydanticType for ProcessedVersion serialization
    processed_content: Optional[List[ProcessedVersion]] = Field(
        default=None,
        sa_column=Column(PydanticType(ProcessedVersion))
    )

    # Timestamps
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    model_config = ConfigDict(
        # NOTE: extra='forbid' has no effect on SQLModel table=True models - SQLModel
        # bypasses pydantic's __init__ and silently discards unknown keys. __init__
        # below enforces the same intent explicitly.
        validate_assignment=True  # Validate when fields are assigned after creation
    )

    def __init__(self, **data):
        """
        Reject unknown fields loudly.

        SQLModel would otherwise drop them silently - a field name typo, or a field
        that exists on PaperMetadata but not here, disappears without any error.
        """
        unknown = set(data) - set(type(self).model_fields)
        if unknown:
            raise TypeError(
                f"Paper() got unknown field(s): {sorted(unknown)}. "
                f"Valid fields: {sorted(type(self).model_fields)}"
            )
        super().__init__(**data)

    def __setattr__(self, name, value):
        """Override to update timestamp when any field changes."""
        # Skip timestamp update during initial object creation
        if hasattr(self, '_initialized') and name != 'updated_at':
            super().__setattr__('updated_at', datetime.now(timezone.utc))
        super().__setattr__(name, value)
        # Mark as initialized after the first complete setup
        if not hasattr(self, '_initialized'):
            super().__setattr__('_initialized', True)

    @field_validator('doi')
    @classmethod
    def validate_doi(cls, v):
        """
        Keep the doi field holding a bare DOI and nothing else.

        URL-form DOIs are normalised; identifiers belonging to another scheme
        (an OpenAlex or arXiv ID) are rejected rather than quietly stored here.
        """
        if v is None:
            return None
        normalized = normalize_doi(v)
        if not is_doi(normalized):
            raise ValueError(
                f"doi must be a bare DOI (10.xxxx/yyyy), got {v!r}. "
                f"Identifiers from other schemes belong in their own field."
            )
        return normalized

    @field_validator('year')
    @classmethod
    def validate_year(cls, v):
        """Validate year is reasonable"""
        if v is not None and (v < 1900 or v > datetime.now().year + 1):
            raise ValueError(f"Year {v} is not reasonable")
        return v

    @field_validator('pdf_path')
    @classmethod
    def validate_paths(cls, v):
        """Ensure paths are absolute if provided"""
        if v is not None and v != "" and not Path(v).is_absolute():
            raise ValueError(f"Path must be absolute: {v}")
        return v

    # Computed properties
    @property
    def is_processed(self) -> bool:
        """Check if paper is fully processed"""
        return self.status == PaperStatus.COMPLETED

    @property
    def has_pdf(self) -> bool:
        """Check if we have a PDF file"""
        return (
            self.pdf_path is not None
            and self.pdf_path != ""
            and Path(self.pdf_path).exists()
        )

    @property
    def has_metadata(self) -> bool:
        """Check if we have meaningful metadata"""
        return self.title is not None or self.abstract is not None

    @property
    def is_fetchable_status(self) -> bool:
        """Check if status indicates we fetched this paper from somewhere"""
        return self.status not in [
            PaperStatus.DOI_NOT_FOUND,
            PaperStatus.NO_PDF_ACCESS,
            PaperStatus.METADATA_AVAILABLE
        ]

    @property
    def should_have_source(self) -> bool:
        """Check if paper should have a source based on its status"""
        return self.is_fetchable_status and self.source is None

    @property
    def has_processed_content(self) -> bool:
        """Check if we have processed markdown content"""
        return self.processed_content is not None and len(self.processed_content) > 0

    def get_content_by_processor(self, processor_name: str) -> Optional[str]:
        """Get content for a specific processor (fast/rich)"""
        if not self.processed_content:
            return None
        for version in self.processed_content:
            if isinstance(version, ProcessedVersion) and version.processor_name == processor_name:
                return version.content
            elif isinstance(version, dict) and version.get("processor_name") == processor_name:
                return version.get("content")
        return None

    def get_latest_content(self) -> Optional[str]:
        """Get the most recently processed content"""
        if not self.processed_content:
            return None
        # Assume list is ordered by timestamp
        latest = self.processed_content[-1]
        if isinstance(latest, ProcessedVersion):
            return latest.content
        elif isinstance(latest, dict):
            return latest.get("content")
        return None

    @property
    def authors_string(self) -> str:
        """Get formatted author string"""
        if not self.authors:
            return "Unknown authors"
        return ", ".join(author.name for author in self.authors)

    def model_dump_tool(self) -> Dict[str, Any]:
        return {
            "id": self.identifier,
            "title": self.title or "",
            "text": self.abstract or "",
            "url": self.pdf_url,
        }

    # Metadata fetching and merging methods
    def merge_from(self, other: 'Paper') -> 'Paper':
        """
        Create new Paper with values from other, keeping non-None values from self.
        Uses Pydantic's model_copy for proper validation.

        Args:
            other: Paper object to merge from

        Returns:
            New Paper object with merged values
        """
        # Get non-None values from other where self has None
        updates = {}
        for field_name in Paper.model_fields:
            self_value = getattr(self, field_name)
            other_value = getattr(other, field_name)

            # Only update if self value is None/empty and other has value
            if self_value is None and other_value is not None:
                updates[field_name] = other_value
            elif (isinstance(self_value, list) and not self_value and
                  isinstance(other_value, list) and other_value):
                # Handle empty lists
                updates[field_name] = other_value

        # Return new Paper with updates
        return self.model_copy(update=updates)