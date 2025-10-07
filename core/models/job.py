"""
Job processing models.

Models for tracking individual processing jobs within the parallel
processing system.
"""

from typing import Optional, Dict, Any
from datetime import datetime, timezone
from sqlmodel import SQLModel, Field, JSON, Column
import uuid

from .enums import JobStatus, JobType


class ProcessingJob(SQLModel, table=True):
    __tablename__ = "processing_jobs"
    """
    Individual processing job within the parallel system.

    Each job represents a single PDF processing task with specific
    configuration and lifecycle tracking.
    """

    # Unique identifiers
    job_id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    entity_id: str                   # Generic entity reference (paper_id, image_id, etc.)

    # Job configuration
    job_type: JobType                # FAST_TEXT or RICH_CONTENT
    queue_name: str                  # "fast" or "rich"

    # Processing details
    input_path: str                  # Path to input file/resource to process
    worker_id: Optional[str] = None  # Which worker is processing this job

    # Lifecycle tracking
    status: JobStatus = JobStatus.QUEUED

    # Timestamps
    submitted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    # Results
    error_message: Optional[str] = None      # Error details if failed
    processing_time_seconds: Optional[float] = None

    # Structured diagnostics (stored as JSON in database)
    system_diagnostics: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    entity_diagnostics: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(JSON))

    @property
    def is_active(self) -> bool:
        """Check if job is currently active (queued or processing)"""
        return self.status in [JobStatus.QUEUED, JobStatus.PROCESSING]

    @property
    def is_complete(self) -> bool:
        """Check if job completed successfully"""
        return self.status == JobStatus.COMPLETED

    @property
    def has_error(self) -> bool:
        """Check if job failed"""
        return self.status == JobStatus.FAILED

    @property
    def duration_seconds(self) -> Optional[float]:
        """Calculate job duration if both timestamps exist"""
        if self.started_at and self.completed_at:
            return (self.completed_at - self.started_at).total_seconds()
        return None

    def mark_started(self, worker_id: str) -> None:
        """Mark job as started by specific worker"""
        self.status = JobStatus.PROCESSING
        self.worker_id = worker_id
        self.started_at = datetime.now(timezone.utc)

    def mark_completed(self, system_diagnostics: Dict[str, Any], entity_diagnostics: Optional[Dict[str, Any]] = None) -> None:
        """Mark job as completed with structured diagnostics"""
        self.status = JobStatus.COMPLETED
        self.completed_at = datetime.now(timezone.utc)
        self.system_diagnostics = system_diagnostics
        self.entity_diagnostics = entity_diagnostics

        if self.started_at:
            self.processing_time_seconds = self.duration_seconds

    def mark_failed(self, error_message: str) -> None:
        """Mark job as failed with error"""
        self.status = JobStatus.FAILED
        self.completed_at = datetime.now(timezone.utc)
        self.error_message = error_message

        if self.started_at:
            self.processing_time_seconds = self.duration_seconds