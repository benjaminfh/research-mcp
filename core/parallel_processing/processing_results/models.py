"""
Generic processing result models for all processors.

Provides type-safe result models that work with any entity type
while maintaining full diagnostic information.
"""

from typing import Optional, Dict, Any
from pydantic import BaseModel

from ..job_management.db_accessor import SystemDiagnostics


class ProcessingResult(BaseModel):
    """
    Generic result from any processor.

    This model works with any entity type by storing entity-specific
    diagnostics as a generic BaseModel, allowing each processor to
    use its appropriate diagnostic model.
    """

    # Processing outcome
    status: str  # "success" or "error"
    error: Optional[str] = None
    processing_time: Optional[float] = None

    # Structured diagnostics
    system_diagnostics: SystemDiagnostics
    entity_diagnostics: Optional[BaseModel] = None  # Entity-specific diagnostic model

    # Processor-specific result data (output paths, extracted content, etc.)
    result_data: Dict[str, Any] = {}

    @property
    def is_success(self) -> bool:
        """Check if processing completed successfully."""
        return self.status == "success"

    @property
    def is_error(self) -> bool:
        """Check if processing failed."""
        return self.status == "error"