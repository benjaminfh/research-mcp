"""
Configuration for PDF processing options.

This module provides a centralized way to configure how PDFs are processed
by the Docling tools. The configuration is internal to the paper fetcher
module and not exposed at the MCP tool level.
"""

from typing import Literal
from pydantic import BaseModel


class ProcessingConfig(BaseModel):
    """Configuration options for PDF processing with Docling."""

    # AI enhancements
    formula_enrichment: bool = True        # Enable formula detection and enhancement
    ocr_enabled: bool = False             # Enable OCR for scanned documents (slower)

    # Content extraction
    extract_tables: bool = True           # Extract and structure tables
    extract_figures: bool = False         # Extract figures/images (larger output)

    # Output configuration
    output_format: Literal["markdown", "text", "json"] = "markdown"
    save_output: bool = True              # Save output to files (vs returning content)

    # Table extraction mode
    table_mode: Literal["fast", "accurate"] = "fast"  # "accurate" uses TableFormer AI


# Default configuration used by the paper fetcher
DEFAULT_PROCESSING_CONFIG = ProcessingConfig()


def create_high_quality_config() -> ProcessingConfig:
    """Create a high-quality processing configuration for important papers."""
    return ProcessingConfig(
        formula_enrichment=True,
        ocr_enabled=False,  # Still off by default due to speed
        extract_tables=True,
        extract_figures=True,  # Enable figures for high-quality processing
        output_format="markdown",
        save_output=True,
        table_mode="accurate"  # Use AI table extraction
    )


def create_fast_config() -> ProcessingConfig:
    """Create a fast processing configuration for bulk processing."""
    return ProcessingConfig(
        formula_enrichment=False,  # Disable for speed
        ocr_enabled=False,
        extract_tables=True,       # Keep tables as they're usually important
        extract_figures=False,
        output_format="markdown",
        save_output=True,
        table_mode="fast"
    )


def create_ocr_config() -> ProcessingConfig:
    """Create configuration optimized for scanned documents."""
    return ProcessingConfig(
        formula_enrichment=True,
        ocr_enabled=True,          # Enable OCR for scanned content
        extract_tables=True,
        extract_figures=False,
        output_format="markdown",
        save_output=True,
        table_mode="accurate"      # OCR documents often have complex tables
    )