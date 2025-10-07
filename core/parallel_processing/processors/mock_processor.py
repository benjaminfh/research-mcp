"""
Mock processor for testing the genericity of the parallel processing system.

This processor demonstrates that the infrastructure can handle any type of
processing job without knowing anything about the specific domain.
"""

from typing import Dict, Any, Optional, Type
import time
import logging
from pydantic import BaseModel

from .base import Processor
from core.models.job import ProcessingJob

logger = logging.getLogger(__name__)


class MockMetadata(BaseModel):
    """
    Mock processing metadata model.

    This demonstrates how processors define their own data models
    that get stored as JSON in the database.
    """
    # Mock processing results
    processing_type: str                      # What kind of mock processing was done
    items_processed: int = 0                  # Number of items processed
    mock_score: float = 0.0                   # Some mock scoring metric
    output_file: Optional[str] = None         # Mock output file path
    success_rate: float = 1.0                 # Mock success metric

    # Mock quality metrics
    quality_check_passed: bool = True         # Mock quality validation
    estimated_accuracy: float = 0.95          # Mock accuracy estimate
    mock_tags: list[str] = []                 # Mock categorization tags


class MockProcessor(Processor):
    """
    Mock processor that simulates processing without doing real work.

    This processor is completely domain-agnostic and demonstrates that
    any type of processing can be plugged into the parallel infrastructure.
    """

    def __init__(self, processing_type: str = "mock_analysis", mock_delay: float = 2.0):
        """
        Initialize mock processor.

        Args:
            processing_type: Type of mock processing to simulate
            mock_delay: How long to simulate processing (seconds)
        """
        self.processing_type = processing_type
        self.mock_delay = mock_delay
        logger.debug(f"MockProcessor initialized: type={processing_type}, delay={mock_delay}s")

    def process(self, job: ProcessingJob) -> Dict[str, Any]:
        """
        Simulate processing by waiting and generating mock results.

        Args:
            job: Processing job containing input_path and entity_id

        Returns:
            Dictionary with mock processing results
        """
        logger.info(f"MockProcessor processing job {job.job_id} for entity {job.entity_id}")

        try:
            # Simulate processing time
            time.sleep(self.mock_delay)

            # Generate mock results based on input
            import hashlib
            import random

            # Use input path for deterministic but varied results
            path_hash = hashlib.md5(job.input_path.encode()).hexdigest()
            random.seed(path_hash[:8])  # Deterministic randomness

            # Generate mock processing results
            result = {
                "status": "success",
                "processing_type": self.processing_type,
                "items_processed": random.randint(50, 200),
                "mock_score": random.uniform(0.7, 0.99),
                "output_file": f"/mock/output/{job.entity_id}_processed.txt",
                "success_rate": random.uniform(0.85, 1.0),
                "quality_check_passed": random.choice([True, True, True, False]),  # 75% pass rate
                "estimated_accuracy": random.uniform(0.90, 0.98),
                "mock_tags": random.sample(
                    ["category_a", "category_b", "category_c", "high_quality", "medium_quality"],
                    k=random.randint(1, 3)
                )
            }

            logger.debug(f"MockProcessor completed job {job.job_id}: "
                        f"items={result['items_processed']}, score={result['mock_score']:.3f}")

            return result

        except Exception as e:
            error_msg = f"MockProcessor error: {str(e)}"
            logger.error(f"MockProcessor failed for job {job.job_id}: {error_msg}")
            return {
                "status": "error",
                "error": error_msg
            }

    def get_lock_key(self, job: ProcessingJob) -> Optional[str]:
        """
        Mock processors don't need locking.

        This demonstrates that processors can choose their own locking strategy.
        PDFs need entity-level locking, but mock processing doesn't.

        Args:
            job: Processing job

        Returns:
            None (no locking needed for mock processing)
        """
        return None

    def get_processor_name(self) -> str:
        """Get canonical name for mock processor."""
        return "mock"

    def get_metadata_model(self) -> Type[BaseModel]:
        """
        Return MockMetadata model for this processor.

        Returns:
            MockMetadata class
        """
        return MockMetadata

    def serialize_result(self, result: Dict[str, Any]) -> Dict[str, Any]:
        """
        Convert mock processing result to MockMetadata dict.

        Args:
            result: Raw result from process() method

        Returns:
            Dictionary matching MockMetadata structure
        """
        logger.debug(f"Serializing mock result: {list(result.keys())}")

        # Create MockMetadata instance from result
        metadata = MockMetadata(
            processing_type=result.get("processing_type", "unknown"),
            items_processed=result.get("items_processed", 0),
            mock_score=result.get("mock_score", 0.0),
            output_file=result.get("output_file"),
            success_rate=result.get("success_rate", 0.0),
            quality_check_passed=result.get("quality_check_passed", False),
            estimated_accuracy=result.get("estimated_accuracy", 0.0),
            mock_tags=result.get("mock_tags", [])
        )

        return metadata.model_dump()

    def validate_result(self, result: Dict[str, Any]) -> bool:
        """
        Check if mock processing result is valid.

        Args:
            result: Raw result from process() method

        Returns:
            True if processing was successful, False if failed
        """
        # Check for error status
        if result.get("status") == "error":
            return False

        # Check for required mock fields
        if not result.get("processing_type") or result.get("items_processed", 0) <= 0:
            return False

        return True

    def get_entity_model(self) -> Type[BaseModel]:
        """
        Return mock entity model.

        Returns a minimal entity model for testing purposes.
        """
        class MockEntity(BaseModel):
            entity_id: str
            metadata: Dict[str, Any]

        return MockEntity