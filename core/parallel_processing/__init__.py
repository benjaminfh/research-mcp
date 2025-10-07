"""
Parallel PDF processing infrastructure.

This module provides concurrent processing capabilities for PDF documents,
replacing the serial ProcessorQueue with a multi-threaded system that can
handle fast (text-only) and rich (AI-enhanced) processing jobs simultaneously.
"""

from core.models.job import ProcessingJob
from core.models.enums import JobStatus, JobType

from .config import PARALLEL_PROCESSING_CONFIG
from .queue_definitions import QUEUE_DEFINITIONS

# Main interfaces
from .parallel_queue_manager import (
    ParallelQueueManager,
    get_parallel_queue_manager
)

# Additional components
from .job_management import get_parallel_db
from .queue_router import get_queue_router
from .worker_pool import get_worker_pool_manager

__all__ = [
    # Core models
    "ProcessingJob",
    "JobStatus",
    "JobType",

    # Configuration
    "PARALLEL_PROCESSING_CONFIG",
    "QUEUE_DEFINITIONS",

    # Main interfaces
    "ParallelQueueManager",
    "get_parallel_queue_manager",

    # Additional components
    "get_parallel_db",
    "get_queue_router",
    "get_worker_pool_manager",
]