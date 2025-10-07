"""
Main orchestrator for parallel processing system.

Coordinates job submission, worker pools, queue routing, and recovery
to provide a unified interface for parallel processing.
"""

import logging
from typing import Optional, Dict, Any, List, Type
from pathlib import Path
from sqlmodel import SQLModel, Session, select
from pydantic import BaseModel
import traceback

from core.models.job import ProcessingJob
from core.models.enums import JobType, JobStatus
from .config import RECOVERY_CONFIG
from .job_management.db_accessor import get_parallel_db
from core.api.responses import JobStatusResponse
from .queue_router import get_queue_router
from .worker_pool import get_worker_pool_manager
from .queue_definitions import get_queue_definition, get_available_queues
from .processors.base import Processor
from core.models.paper import Paper
from .processors.pdf_processor import PDFProcessor

logger = logging.getLogger(__name__)


class ParallelQueueManager:
    """
    Main orchestrator for the parallel processing system.

    Provides the primary interface for submitting jobs, checking status,
    and managing the overall parallel processing workflow.
    """

    def __init__(self):
        """Initialize the parallel processing system."""
        self.db = get_parallel_db()
        self.router = get_queue_router()
        self.pool_manager = get_worker_pool_manager()

        # System state
        self.is_running = False

        # Register entity types and their processors (type-safe mapping)
        self.registered_processors: Dict[Type[BaseModel], Type[Processor]] = {}
        self.job_type_to_processor_type: Dict[JobType, Type[Processor]] = {}

        # Initialize entity type registrations
        self._register_entity_types()

        logger.info("Parallel queue manager initialized")

    def _register_entity_types(self) -> None:
        """
        Register entity types with their corresponding processors.
        This creates the type-safe mapping for job submission.
        """
        # Register Paper entity with PDFProcessor
        self.registered_processors[Paper] = PDFProcessor

        logger.info(f"Registered {len(self.registered_processors)} entity types")

    def start(self) -> None:
        """
        Start the parallel processing system.

        This initializes database tables, performs crash recovery,
        and starts all worker pools.
        """
        if self.is_running:
            logger.warning("Parallel queue manager already running")
            return

        logger.info("Starting parallel processing system...")

        try:
            # Ensure database tables exist (SQLModel creates tables automatically in get_parallel_db())

            # Initialize entity table schemas
            self._initialize_entity_schemas()

            # Perform crash recovery
            if RECOVERY_CONFIG["startup_cleanup"]:
                self._recover_from_crash()

            # Start worker pools
            self.pool_manager.start_all_pools()

            self.is_running = True
            logger.info("Parallel processing system started successfully")

        except Exception as e:
            logger.error(f"Failed to start parallel processing system: {e}")
            raise

    def stop(self, timeout: float = 30.0) -> None:
        """
        Stop the parallel processing system gracefully.

        Args:
            timeout: Maximum time to wait for workers to finish current jobs
        """
        if not self.is_running:
            return

        logger.info("Stopping parallel processing system...")

        try:
            # Stop all worker pools
            self.pool_manager.stop_all_pools(timeout)

            self.is_running = False
            logger.info("Parallel processing system stopped")

        except Exception as e:
            logger.error(f"Error stopping parallel processing system: {e}")

    def submit_job(self, entity: BaseModel, input_path: str, job_type: JobType) -> Optional[str]:
        """
        Submit a processing job with type-safe entity.

        Args:
            entity: Must be an instance of a registered entity type (Paper, Image, etc.)
            input_path: Path to input file to process
            job_type: Type of processing (FAST_TEXT or RICH_CONTENT)

        Returns:
            Job ID if successfully submitted, None if submission failed

        Raises:
            ValueError: If system is not running, entity type not registered, or parameters invalid
        """
        if not self.is_running:
            raise ValueError("Parallel processing system is not running")

        if not Path(input_path).exists():
            raise ValueError(f"Input file not found: {input_path}")

        # Get the entity's class and validate it's registered
        entity_class = type(entity)
        if entity_class not in self.registered_processors:
            raise ValueError(
                f"No processor registered for entity type {entity_class.__name__}. "
                f"Registered types: {[cls.__name__ for cls in self.registered_processors.keys()]}"
            )

        # Get entity ID (assumes all entities have identifier field)
        if not hasattr(entity, 'identifier'):
            raise ValueError(f"Entity {entity_class.__name__} must have an 'identifier' field")

        entity_id = entity.identifier

        # Atomic transaction: Store entity + check existing job + create new job
        try:
            with Session(self.db.engine) as session:
                # 1. Store the entity first
                session.add(entity)
                session.flush()  # Write to DB but don't commit yet

                # 2. Check for existing job within same transaction
                statement = select(ProcessingJob).where(
                    ProcessingJob.entity_id == entity_id,
                    ProcessingJob.job_type == job_type
                )
                existing_job = session.exec(statement).first()

                if existing_job:
                    logger.info(f"Job already exists for {entity_id}, {job_type.value}: {existing_job.job_id}")
                    return existing_job.job_id

                # 3. Create and add new processing job
                job = ProcessingJob(
                    entity_id=entity_id,
                    input_path=input_path,
                    job_type=job_type,
                    queue_name=job_type.value,  # Job type enum value is the queue name
                )
                session.add(job)

                # 4. Commit both entity and job atomically
                session.commit()

                logger.info(f"Stored entity {entity_id} and job {job.job_id} atomically")

                # 5. Route job to queue (after successful commit)
                if self.router.route_job(job):
                    logger.info(f"Submitted {job_type.value} job {job.job_id} for entity {entity_id}")
                    return job.job_id
                else:
                    # Job couldn't be routed (queue full) - mark as failed
                    with Session(self.db.engine) as retry_session:
                        retry_session.add(job)
                        job.mark_failed("Queue full - could not route job")
                        retry_session.commit()
                    logger.warning(f"Failed to route job {job.job_id} - queue full")
                    return None

        except Exception as e:
            logger.error(f"Failed to submit job for {entity_id}: {e}")
            logger.error(traceback.format_exc())
            return None


    def get_job_status(self, job_id: str) -> Optional[JobStatusResponse]:
        """
        Get status of a specific job.

        Args:
            job_id: Job identifier

        Returns:
            Structured job status response or None if job not found
        """
        with Session(self.db.engine) as session:
            statement = select(ProcessingJob).where(ProcessingJob.job_id == job_id)
            job = session.exec(statement).first()
        if not job:
            return None

        # Create structured response using JobStatusResponse model
        status = JobStatusResponse(
            job_id=job.job_id,
            entity_id=job.entity_id,
            job_type=job.job_type.value,
            status=job.status,
            submitted_at=job.submitted_at.isoformat(),
            started_at=job.started_at.isoformat() if job.started_at else None,
            completed_at=job.completed_at.isoformat() if job.completed_at else None,
            processing_time_seconds=job.processing_time_seconds,
            worker_id=job.worker_id,
            error_message=job.error_message,
        )

        # Add diagnostic metadata if completed
        if job.is_complete:
            # Combine system and entity diagnostics into processor_metadata for backward compatibility
            processor_metadata = {}
            if job.system_diagnostics:
                processor_metadata.update(job.system_diagnostics)
            if job.entity_diagnostics:
                processor_metadata["entity_diagnostics"] = job.entity_diagnostics
            status.processor_metadata = processor_metadata if processor_metadata else None

        return status

    def get_entity_jobs(self, entity_id: str) -> List[JobStatusResponse]:
        """
        Get all jobs for a specific entity.

        Args:
            entity_id: Entity identifier

        Returns:
            List of structured job status responses
        """
        with Session(self.db.engine) as session:
            statement = select(ProcessingJob).where(ProcessingJob.entity_id == entity_id)
            jobs = session.exec(statement).all()
        return [status for job in jobs if job and (status := self.get_job_status(job.job_id))]

    # get_paper_versions method removed - this was PDF-specific.
    # Processors handle their own versioning logic if needed.

    def cancel_job(self, job_id: str) -> bool:
        """
        Cancel a queued job (cannot cancel jobs that are already processing).

        Args:
            job_id: Job identifier

        Returns:
            True if job was cancelled, False if not found or cannot be cancelled
        """
        with Session(self.db.engine) as session:
            statement = select(ProcessingJob).where(ProcessingJob.job_id == job_id)
            job = session.exec(statement).first()
        if not job:
            return False

        if job.status != JobStatus.QUEUED:
            logger.warning(f"Cannot cancel job {job_id} with status {job.status.value}")
            return False

        # Mark as cancelled
        job.status = JobStatus.CANCELLED
        with Session(self.db.engine) as session:
            session.add(job)
            session.commit()

        logger.info(f"Cancelled job {job_id}")
        return True

    def get_system_status(self) -> Dict[str, Any]:
        """Get overall system status and health."""
        pool_statuses = self.pool_manager.get_all_pool_statuses()
        queue_depths = self.router.get_all_queue_depths()
        queue_stats = self.router.get_queue_stats()

        # Get recent job counts
        with Session(self.db.engine) as session:
            queued_jobs = session.exec(select(ProcessingJob).where(ProcessingJob.status == JobStatus.QUEUED)).all()
            processing_jobs = session.exec(select(ProcessingJob).where(ProcessingJob.status == JobStatus.PROCESSING)).all()
            completed_jobs = session.exec(select(ProcessingJob).where(ProcessingJob.status == JobStatus.COMPLETED)).all()
            failed_jobs = session.exec(select(ProcessingJob).where(ProcessingJob.status == JobStatus.FAILED)).all()

        recent_jobs = {
            "queued": len(queued_jobs),
            "processing": len(processing_jobs),
            "completed": len(completed_jobs),
            "failed": len(failed_jobs),
        }

        return {
            "is_running": self.is_running,
            "worker_pools": pool_statuses,
            "queue_depths": queue_depths,
            "queue_stats": queue_stats,
            "recent_jobs": recent_jobs,
            "system_capacity": self.pool_manager.get_total_capacity(),
            "available_capacity": self.pool_manager.get_available_capacity(),
            "utilization": self.pool_manager.get_system_utilization(),
        }

    def _initialize_entity_schemas(self) -> None:
        """
        Create all entity tables at startup.

        This is the ONLY place where ensure_table_schema() is called.
        Discovers all processor types from queue definitions and creates
        tables for each unique entity model.
        """
        seen_processor_types = set()

        logger.info("Initializing entity table schemas...")

        for queue_name in get_available_queues():
            try:
                queue_def = get_queue_definition(queue_name)
                temp_processor = queue_def["processor_factory"]()
                processor_type = type(temp_processor)

                # Map job type to processor type (for all queues using this processor)
                for job_type in JobType:
                    if job_type.value == queue_name:
                        self.job_type_to_processor_type[job_type] = processor_type
                        break

                if processor_type in seen_processor_types:
                    continue

                # Tables are created automatically by SQLModel.metadata.create_all() in get_parallel_db()
                seen_processor_types.add(processor_type)
                logger.info(f"Schema initialized for {processor_type.__name__}")

            except Exception as e:
                logger.error(f"Failed to initialize schema for queue '{queue_name}': {e}")
                raise

        logger.info(f"Entity schema initialization complete: {len(seen_processor_types)} processor types registered")

    def _recover_from_crash(self) -> None:
        """
        Perform crash recovery on startup.

        Implements KISS approach:
        1. Mark any PROCESSING jobs as FAILED (they were interrupted)
        2. Delete any QUEUED jobs (they were in in-memory queue and lost)
        3. Clear in-memory queues
        """
        logger.info("Performing crash recovery...")

        try:
            with Session(self.db.engine) as session:
                # 1. Mark any PROCESSING jobs as FAILED
                processing_statement = select(ProcessingJob).where(ProcessingJob.status == JobStatus.PROCESSING)
                processing_jobs = session.exec(processing_statement).all()

                if processing_jobs:
                    logger.info(f"Found {len(processing_jobs)} interrupted PROCESSING jobs, marking as failed")
                    for job in processing_jobs:
                        job.mark_failed("System restart - job interrupted")
                        session.add(job)

                # 2. Delete any QUEUED jobs (crude garbage collection)
                # These jobs were in the in-memory queue and are now orphaned
                queued_statement = select(ProcessingJob).where(ProcessingJob.status == JobStatus.QUEUED)
                queued_jobs = session.exec(queued_statement).all()

                if queued_jobs:
                    logger.info(f"Found {len(queued_jobs)} orphaned QUEUED jobs, deleting them")
                    for job in queued_jobs:
                        session.delete(job)

                # Commit all cleanup operations
                session.commit()

            # Clear in-memory queues (they're empty after restart anyway)
            cleared = self.router.clear_all_queues()
            if any(cleared.values()):
                logger.info(f"Cleared queues: {cleared}")

            logger.info("Crash recovery complete")

        except Exception as e:
            logger.error(f"Error during crash recovery: {e}")
            raise

    def get_health_summary(self) -> Dict[str, Any]:
        """Get concise health summary for monitoring."""
        system_status = self.get_system_status()

        # Calculate overall health metrics
        total_workers = sum(
            pool["total_workers"] for pool in system_status["worker_pools"].values()
        )
        healthy_workers = sum(
            pool["healthy_workers"] for pool in system_status["worker_pools"].values()
        )

        return {
            "system_healthy": self.is_running and (healthy_workers / max(1, total_workers)) > 0.5,
            "total_workers": total_workers,
            "healthy_workers": healthy_workers,
            "worker_health_percentage": (healthy_workers / max(1, total_workers)) * 100,
            "queue_depths": system_status["queue_depths"],
            "can_accept_fast": self.router.can_accept_job(JobType.FAST_TEXT),
            "can_accept_rich": self.router.can_accept_job(JobType.RICH_CONTENT),
            "active_jobs": system_status["recent_jobs"]["processing"],
        }



# Singleton instance
_manager_instance: Optional[ParallelQueueManager] = None


def get_parallel_queue_manager() -> ParallelQueueManager:
    """Get singleton parallel queue manager."""
    global _manager_instance
    if _manager_instance is None:
        _manager_instance = ParallelQueueManager()
    return _manager_instance