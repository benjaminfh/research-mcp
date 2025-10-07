"""
Paper fetcher with intelligent fallback and automatic PDF processing.
"""

from .paper_fetcher_parallel import (
    fetch_paper_async,
    fetch_paper_by_identifier_async,
    check_paper_availability_async,
    batch_check_availability_async,
    prefetch_papers_background
)
from core.parallel_processing.processors.processing_config import (
    ProcessingConfig,
    DEFAULT_PROCESSING_CONFIG,
    create_high_quality_config,
    create_fast_config,
    create_ocr_config
)

__all__ = [
    "fetch_paper_async",
    "fetch_paper_by_identifier_async",
    "check_paper_availability_async",
    "batch_check_availability_async",
    "prefetch_papers_background",
    "ProcessingConfig",
    "DEFAULT_PROCESSING_CONFIG",
    "create_high_quality_config",
    "create_fast_config",
    "create_ocr_config"
]
