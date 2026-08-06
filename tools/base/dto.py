"""
Shared dataclasses for paper repository implementations.
Provides standardized response formats across all paper sources.
"""

from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, field_validator
from core.models.enums import PaperSource, SourceType
from core.models.identifiers import normalize_doi, is_doi
from enum import Enum


class PaperMetadata(BaseModel):
    """
    Standardized paper metadata across all sources.

    This provides a common format for paper information regardless of which
    source it came from (ArXiv, OpenAlex, S2, PDF Mirrors, etc).
    """
    identifier: str
    title: Optional[str] = None
    authors: List[str] = Field(default_factory=list)
    abstract: Optional[str] = None
    published_date: Optional[str] = None
    year: Optional[int] = None
    # venue: Optional[str] = None
    pdf_url: Optional[str] = None
    doi: Optional[str] = None
    arxiv_id: Optional[str] = None
    openalex_id: Optional[str] = None
    s2_paper_id: Optional[str] = None
    citation_count: Optional[int] = None
    source: Optional[PaperSource] = None
    raw_metadata: Optional[Dict[str, Any]] = None

    @field_validator('doi')
    @classmethod
    def validate_doi(cls, v):
        """
        Keep the doi field holding a bare DOI and nothing else.

        Mirrors Paper.validate_doi so the invariant holds on the way in from a
        repository as well as on the persisted entity.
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


class DownloadResult(BaseModel):
    """
    Standardized download result across all sources.

    Provides consistent response format whether downloading from ArXiv,
    PDF Mirrors, or any other source.
    """
    success: bool
    local_path: Optional[str] = None
    error: Optional[str] = None
    source: Optional[PaperSource] = None
    file_size_mb: Optional[float] = None
    download_time_seconds: Optional[float] = None

    def __bool__(self) -> bool:
        """Allow using download result in boolean context."""
        return self.success


class SearchResult(BaseModel):
    """
    Container for search results from any source.
    """
    papers: List[PaperMetadata] = Field(default_factory=list)
    total_count: Optional[int] = None
    source: Optional[PaperSource] = None
    query: Optional[str] = None
    error: Optional[str] = None

    def __bool__(self) -> bool:
        """Allow using search result in boolean context."""
        return bool(self.papers) and self.error is None

    def __len__(self) -> int:
        """Allow len() on search results."""
        return len(self.papers)

    def __iter__(self):
        """Allow iteration over papers."""
        return iter(self.papers)
    
    @staticmethod
    def empty_search_result(source: Optional[PaperSource] = None, query: Optional[str] = None, error: Optional[str] = None) -> "SearchResult":
        return SearchResult(
            papers=[],
            total_count=0,
            source=source,
            query=query,
            error=error
        )

    def model_dump_tool(self) -> List[Dict[str, Any]]:
        return [
            {
                "id": paper.identifier,
                "title": paper.title,
                "url": paper.pdf_url or "example.com",
            }
            for paper in self.papers
        ]


class PaperAvailability(BaseModel):
    """
    Container for availability of a paper.
    """
    identifier: str = Field(description="Unique identifier for the paper")
    available: bool = Field(description="Whether the paper is available")
    sources: List[PaperSource] = Field(description="Sources that the paper is available from")


class ToolSearchItem(BaseModel):
    """
    Container for search results from any tool.
    """
    id: str = Field(description="Unique identifier for the paper")
    title: str = Field(description="Paper title")
    url: str = Field(description="Direct link to paper (DOI URL when available)")


class MCPResponseContent(BaseModel):
    """
    Container for MCP response content.
    """
    type: str = Field(description="Type of the MCP response content (text, image or resource)")
    text: str = Field(description="Text of the MCP response content")


class MCPResponse(BaseModel):
    """
    Container for MCP response.
    """
    content: List[MCPResponseContent] = Field(description="Content of the MCP response")


class SearchToolResult(BaseModel):
    id: str
    title: str
    url: str


class SearchToolResults(BaseModel):
    results: Optional[List[SearchToolResult]] = None


class FetchToolResult(BaseModel):
    id: str
    title: str
    text: str
    url: str
    metadata: dict