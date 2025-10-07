"""
Abstract base class for job processors in the parallel processing system.

This interface allows the parallel processing infrastructure to be completely
generic and work with any type of processing job, not just PDFs.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, Type
from pydantic import BaseModel

from core.models.job import ProcessingJob
from ..processing_results.models import ProcessingResult


class Processor(ABC):
    """
    Abstract base class for all job processors.

    Processors handle the actual work of processing jobs while the infrastructure
    manages queuing, workers, locking, and job lifecycle.
    """

    @abstractmethod
    def process(self, job: ProcessingJob) -> ProcessingResult:
        """
        Process a job and return structured results.

        Args:
            job: The job to process

        Returns:
            ProcessingResult containing:
            - status: "success" or "error"
            - system_diagnostics: SystemDiagnostics model
            - entity_diagnostics: Entity-specific diagnostic model (optional)
            - result_data: Processor-specific result fields

        Raises:
            Exception: If processing fails unexpectedly
        """
        pass

    @abstractmethod
    def get_lock_key(self, job: ProcessingJob) -> Optional[str]:
        """
        Get the key to use for locking this job.

        Args:
            job: The job to process

        Returns:
            String key for locking (e.g., entity_id for PDF processing)
            or None if no locking is needed
        """
        pass

    @abstractmethod
    def get_processor_name(self) -> str:
        """
        Get the canonical name for this processor instance.

        This is the authoritative source for processor naming used in:
        - ProcessedVersion.processor_name
        - Version deduplication
        - Logging and diagnostics

        Returns:
            Processor name (e.g., "fast", "rich", "thumbnail")
        """
        pass

    def get_metadata_model(self) -> Optional[Type[BaseModel]]:
        """
        Return the Pydantic model class for processor-specific metadata.

        This model defines the structure of data that will be stored
        in the processor_metadata JSON field.

        Returns:
            Pydantic BaseModel class for metadata, or None if not used
        """
        return None


    def validate_result(self, result: ProcessingResult) -> bool:
        """
        Check if processing result is valid/successful.

        Args:
            result: ProcessingResult from process() method

        Returns:
            True if result indicates successful processing,
            False if it indicates failure
        """
        return result.is_success

    # Optional entity management methods

    def update_entity_after_processing(self, entity_id: str, result: ProcessingResult) -> None:
        """
        Update entity with processing results.

        Optional method for processors that manage entities.
        Base implementation does nothing.

        Args:
            entity_id: Identifier of the entity to update
            result: Processing results from process() method
        """
        pass

    def get_entity_model(self) -> Optional[Type[BaseModel]]:
        """
        Return the Pydantic model for this processor's entity.

        Optional method for processors that manage entities.
        Base implementation returns None.

        Returns:
            The entity model class (Paper, Image, Video, etc.) or None
        """
        return None