"""
Queue definitions for the parallel processing system using factory pattern.

This module defines all processing queues with their configurations and
processor factories. Adding new queue types is as simple as adding a new
entry to QUEUE_DEFINITIONS.
"""

from typing import Dict, Any, Callable
from .processors import PDFProcessor, MockProcessor
from .processors.processing_config import ProcessingConfig
from .processors import Processor

# Type alias for processor factory functions
ProcessorFactory = Callable[[], 'Processor']

# Queue definitions with processor factories
QUEUE_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    "fast": {
        "workers": 3,
        "processor_factory": lambda: PDFProcessor(ProcessingConfig(
            formula_enrichment=False,        # Skip AI formula processing for speed
            extract_figures=False,           # No figure extraction for fast processing
            extract_tables=True,             # Basic table extraction is still useful
            output_format="markdown",
            save_output=True,
            table_mode="fast",               # Fast table processing
            ocr_enabled=False,
        )),
        "timeout": 300,  # 5 minutes - fast jobs should be quick
        "description": "Fast PDF text extraction without AI processing"
    },

    "rich": {
        "workers": 2,
        "processor_factory": lambda: PDFProcessor(ProcessingConfig(
            formula_enrichment=True,         # Key difference - AI formula processing
            extract_figures=True,            # Extract figures for comprehensive content
            extract_tables=True,             # Full table extraction
            output_format="markdown",
            save_output=True,
            table_mode="accurate",           # AI-powered table extraction
            ocr_enabled=False,
        )),
        "timeout": 1800,  # 30 minutes - rich jobs take longer
        "description": "Rich PDF processing with AI formula extraction"
    },

    "mock": {
        "workers": 1,
        "processor_factory": lambda: MockProcessor(
            processing_type="test_processing",
            mock_delay=0.5  # Short delay for testing
        ),
        "timeout": 60,  # 1 minute - mock jobs are quick
        "description": "Mock processor for testing genericity"
    }
}

# Total workers: 6 (5 production + 1 test)


def get_queue_definition(queue_name: str) -> Dict[str, Any]:
    """
    Get queue definition by name.

    Args:
        queue_name: Name of the queue ("fast" or "rich")

    Returns:
        Queue definition dictionary

    Raises:
        KeyError: If queue_name is not defined
    """
    if queue_name not in QUEUE_DEFINITIONS:
        available = ", ".join(QUEUE_DEFINITIONS.keys())
        raise KeyError(f"Unknown queue '{queue_name}'. Available queues: {available}")

    return QUEUE_DEFINITIONS[queue_name]


def get_available_queues() -> list[str]:
    """
    Get list of all available queue names.

    Returns:
        List of queue names
    """
    return list(QUEUE_DEFINITIONS.keys())


def get_total_workers() -> int:
    """
    Get total number of workers across all queues.

    Returns:
        Total worker count
    """
    return sum(queue["workers"] for queue in QUEUE_DEFINITIONS.values())


def validate_queue_definitions() -> None:
    """
    Validate all queue definitions have required fields.

    Raises:
        ValueError: If any queue definition is invalid
    """
    required_fields = ["workers", "processor_factory", "timeout", "description"]

    for queue_name, queue_def in QUEUE_DEFINITIONS.items():
        for field in required_fields:
            if field not in queue_def:
                raise ValueError(f"Queue '{queue_name}' missing required field '{field}'")

        # Validate field types
        if not isinstance(queue_def["workers"], int) or queue_def["workers"] < 1:
            raise ValueError(f"Queue '{queue_name}' workers must be positive integer")

        if not isinstance(queue_def["timeout"], (int, float)) or queue_def["timeout"] <= 0:
            raise ValueError(f"Queue '{queue_name}' timeout must be positive number")

        if not callable(queue_def["processor_factory"]):
            raise ValueError(f"Queue '{queue_name}' processor_factory must be callable")

        if not isinstance(queue_def["description"], str):
            raise ValueError(f"Queue '{queue_name}' description must be string")

        # Test that processor factory actually works
        try:
            processor = queue_def["processor_factory"]()
            if not isinstance(processor, Processor):
                raise ValueError(f"Queue '{queue_name}' processor_factory must return Processor instance")
        except Exception as e:
            raise ValueError(f"Queue '{queue_name}' processor_factory failed: {e}")


# Validate on import
validate_queue_definitions()