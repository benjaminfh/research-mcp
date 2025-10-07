"""
Processors module for parallel processing system.

This module contains all processor implementations that can be used
with the generic parallel processing infrastructure.
"""

from .base import Processor
from .pdf_processor import PDFProcessor
from .mock_processor import MockProcessor

__all__ = [
    "Processor",
    "PDFProcessor",
    "MockProcessor"
]