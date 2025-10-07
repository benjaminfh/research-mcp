"""
API response models for the research MCP system.

Structured response models for job status queries and other API endpoints.
"""

from typing import Optional
from pydantic import BaseModel

from ..models.enums import JobStatus


class JobStatusResponse(BaseModel):
    """Structured response for job status queries."""
    job_id: str
    entity_id: str
    job_type: str
    status: JobStatus
    submitted_at: str
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    processing_time_seconds: Optional[float] = None
    worker_id: Optional[str] = None
    error_message: Optional[str] = None
    processor_metadata: Optional[dict] = None  # Contains system + entity diagnostics