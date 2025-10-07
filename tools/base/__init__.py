"""
Base classes and models for paper repository implementations.

This package provides:
- PaperRepositoryBase: Abstract base class with capability pattern
- Shared dataclasses: PaperMetadata, DownloadResult, SearchResult
- SourceType enum for categorizing repositories

Usage:
    from tools.base import PaperRepositoryBase, PaperMetadata, DownloadResult
"""

from .paper_repository_base import PaperRepositoryBase
from .dto import (
    PaperMetadata,
    DownloadResult,
    SearchResult,
    PaperAvailability,
    ToolSearchItem,
)
from core.models.enums import SourceType

__all__ = [
    "PaperRepositoryBase",
    "PaperMetadata",
    "DownloadResult",
    "SearchResult",
    "SourceType",
    "PaperAvailability",
    "ToolSearchItem",
]