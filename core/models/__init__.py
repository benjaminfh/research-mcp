"""
Core model definitions for the research paper system.

This package provides all domain models and enums used throughout the system.
"""

from .enums import PaperStatus, PaperSource, JobStatus, JobType, SourceType
from .paper import Paper, Author, ProcessedVersion, PaperProcessingDiagnostics
from .job import ProcessingJob

__all__ = [
    # Enums
    "PaperStatus",
    "PaperSource",
    "JobStatus",
    "JobType",
    "SourceType",

    # Paper models
    "Paper",
    "Author",
    "ProcessedVersion",
    "PaperProcessingDiagnostics",

    # Job models
    "ProcessingJob",
]