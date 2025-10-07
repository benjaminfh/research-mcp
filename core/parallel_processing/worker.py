"""
Worker implementation for parallel PDF processing.

Workers execute PDF processing jobs with paper-level database locking
to ensure safe concurrent access across multiple workers.
"""

import threading
import time
import logging
from contextlib import nullcontext
from typing import Optional, Dict, Any
from pathlib import Path
from sqlmodel import Session

from core.models.job import ProcessingJob
from core.models.enums import JobStatus, JobType
from .processing_results.models import ProcessingResult
from .queue_definitions import get_queue_definition
from .processors import Processor
from .job_management.db_accessor import get_parallel_db
from .queue_router import get_queue_router

logger = logging.getLogger(__name__)


class ProcessingWorker:
    """
    Individual worker thread for processing PDF jobs.

    Each worker processes jobs from a specific queue (fast or rich)
    using paper-level database locking for safe concurrent access.
    """

    def __init__(self, worker_id: str, queue_name: str):
        """
        Initialize worker with processor injection via factory.

        Args:
            worker_id: Unique identifier for this worker (e.g., "fast-0")
            queue_name: Queue this worker processes ("fast" or "rich")
        """
        self.worker_id = worker_id
        self.queue_name = queue_name
        self.db = get_parallel_db()

        # Inject processor via factory from queue definition
        queue_def = get_queue_definition(queue_name)
        self.processor: Processor = queue_def["processor_factory"]()
        self.timeout = queue_def["timeout"]

        # Worker state
        self.is_running = False
        self.thread: Optional[threading.Thread] = None
        self.current_job: Optional[ProcessingJob] = None

        # Statistics
        self.jobs_processed = 0
        self.jobs_failed = 0
        self.total_processing_time = 0.0
        self.started_at: Optional[float] = None

        logger.info(f"Worker {self.worker_id} initialized for {self.queue_name} queue "
                   f"with processor {self.processor.__class__.__name__}")

    def start(self) -> None:
        """Start the worker thread."""
        if self.is_running:
            logger.warning(f"Worker {self.worker_id} already running")
            return

        self.is_running = True
        self.started_at = time.time()
        self.thread = threading.Thread(
            target=self._work_loop,
            name=f"Worker-{self.worker_id}",
            daemon=True
        )
        self.thread.start()
        logger.info(f"Worker {self.worker_id} started")

    def stop(self) -> None:
        """Stop the worker thread gracefully."""
        if not self.is_running:
            return

        self.is_running = False
        logger.info(f"Worker {self.worker_id} stopping...")

        # Wait for current job to complete (up to 30 seconds)
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=30)

        logger.info(f"Worker {self.worker_id} stopped")

    def process_job(self, job: ProcessingJob) -> bool:
        """
        Process a single job with paper-level locking.

        Args:
            job: Job to process

        Returns:
            True if job completed successfully, False if failed
        """
        self.current_job = job

        try:
            # Get lock key from processor (may be None)
            lock_key = self.processor.get_lock_key(job)

            # Use appropriate locking strategy based on processor
            if lock_key:
                lock_context = self.db.entity_lock(lock_key)
            else:
                lock_context = nullcontext()

            with lock_context:
                return self._process_job_locked(job)

        except Exception as e:
            logger.error(f"Worker {self.worker_id} failed to process job {job.job_id}: {e}")
            job.mark_failed(f"Unexpected error: {str(e)}")
            with Session(self.db.engine) as session:
                session.add(job)
                session.commit()
            return False

        finally:
            self.current_job = None

    def process_job_by_id(self, job_id: str) -> bool:
        """
        Process a job by ID, fetching fresh from database.

        Args:
            job_id: ID of job to process

        Returns:
            True if job completed successfully, False if failed
        """
        try:
            # Fetch fresh job from database
            with Session(self.db.engine) as session:
                job = session.get(ProcessingJob, job_id)
                if job is None:
                    logger.warning(f"Job {job_id} not found in database, skipping")
                    return False

                # Store reference for status reporting
                self.current_job = job

                # Get lock key from processor (may be None)
                lock_key = self.processor.get_lock_key(job)

            # Use appropriate locking strategy based on processor
            if lock_key:
                lock_context = self.db.entity_lock(lock_key)
            else:
                lock_context = nullcontext()

            with lock_context:
                return self._process_job_locked_by_id(job_id)

        except Exception as e:
            logger.error(f"Worker {self.worker_id} failed to process job {job_id}: {e}")

            # Handle failure in separate transaction
            try:
                with Session(self.db.engine) as session:
                    job = session.get(ProcessingJob, job_id)
                    if job:
                        job.mark_failed(f"Unexpected error: {str(e)}")
                        session.add(job)
                        session.commit()
            except Exception as commit_error:
                logger.error(f"Failed to mark job {job_id} as failed: {commit_error}")

            return False

        finally:
            self.current_job = None

    def _process_job_locked_by_id(self, job_id: str) -> bool:
        """
        Process job by ID within appropriate lock (internal method).

        This method assumes we already hold any necessary locks.
        Uses atomic transaction for entity + job updates.
        """
        start_time = time.time()

        try:
            # Single atomic transaction for all database operations
            with Session(self.db.engine) as session:
                # Fetch job to get attached instance
                job = session.get(ProcessingJob, job_id)
                if job is None:
                    logger.error(f"Job {job_id} disappeared from database")
                    return False

                # Store job data for processing and logging
                job_type = job.job_type.value
                entity_id = job.entity_id

                # Mark job as started
                job.mark_started(self.worker_id)
                session.add(job)
                session.flush()  # Persist started status immediately

                logger.info(f"Worker {self.worker_id} processing {job_id} ({job_type}) for entity {entity_id}")

                # Create a minimal job-like object for processor compatibility
                # (Processor shouldn't modify the job object, just read from it)
                job_for_processor = ProcessingJob(
                    job_id=job.job_id,
                    entity_id=job.entity_id,
                    input_path=job.input_path,
                    job_type=job.job_type,
                    queue_name=job.queue_name
                )

                # Process using injected processor (this may take a long time)
                result: ProcessingResult = self.processor.process(job_for_processor)

                # Check if processing succeeded
                if result.is_error:
                    error_msg = result.error or "Processing failed"

                    # Update entity with error status (within same transaction)
                    self.processor.update_entity_after_processing(entity_id, result, session=session)

                    # Mark job as failed (within same transaction)
                    job.mark_failed(error_msg)
                    session.add(job)

                    # Commit all changes atomically
                    session.commit()

                    logger.error(f"Processing failed for {job_id}: {error_msg}")
                    return False

                # Extract diagnostics from ProcessingResult and serialize for storage
                # Validate diagnostics are proper Pydantic models before serialization
                if result.system_diagnostics and not hasattr(result.system_diagnostics, 'model_dump'):
                    raise ValueError(f"system_diagnostics must be a Pydantic model with model_dump() method, got {type(result.system_diagnostics)}")
                if result.entity_diagnostics and not hasattr(result.entity_diagnostics, 'model_dump'):
                    raise ValueError(f"entity_diagnostics must be a Pydantic model with model_dump() method, got {type(result.entity_diagnostics)}")

                system_diagnostics = result.system_diagnostics.model_dump() if result.system_diagnostics else {}
                entity_diagnostics = result.entity_diagnostics.model_dump() if result.entity_diagnostics else None

                # Update entity with processing results (within same transaction)
                self.processor.update_entity_after_processing(entity_id, result, session=session)

                # Mark job as completed with structured diagnostics (within same transaction)
                job.mark_completed(system_diagnostics, entity_diagnostics)
                session.add(job)

                # Commit all changes atomically (entity + job)
                session.commit()

                processing_time = time.time() - start_time
                self.jobs_processed += 1
                self.total_processing_time += processing_time

                logger.info(f"Worker {self.worker_id} completed {job_id} in {processing_time:.1f}s")
                return True

        except Exception as e:
            processing_time = time.time() - start_time
            error_msg = f"Processing error after {processing_time:.1f}s: {str(e)}"

            # Handle failure in separate transaction (previous one may have been rolled back)
            try:
                with Session(self.db.engine) as session:
                    job = session.get(ProcessingJob, job_id)
                    if job:
                        job.mark_failed(error_msg)
                        session.add(job)
                        session.commit()
            except Exception as commit_error:
                logger.error(f"Failed to mark job {job_id} as failed: {commit_error}")

            self.jobs_failed += 1
            logger.error(f"Worker {self.worker_id} failed {job_id}: {error_msg}")
            return False

    def _process_job_locked(self, job: ProcessingJob) -> bool:
        """
        Process job within appropriate lock (internal method).

        This method assumes we already hold any necessary locks.
        Uses atomic transaction for entity + job updates.
        """
        start_time = time.time()

        # Store job_id for logging - the job object may become detached
        job_id = job.job_id
        job_type = job.job_type.value
        entity_id = job.entity_id

        try:
            # Single atomic transaction for all database operations
            with Session(self.db.engine) as session:
                # Re-fetch job to get attached instance
                fresh_job = session.get(ProcessingJob, job_id)
                if fresh_job is None:
                    logger.error(f"Job {job_id} disappeared from database")
                    return False

                # Mark job as started
                fresh_job.mark_started(self.worker_id)
                session.add(fresh_job)
                session.flush()  # Persist started status immediately

                logger.info(f"Worker {self.worker_id} processing {job_id} ({job_type}) for entity {entity_id}")

                # Process using injected processor (this may take a long time)
                # Note: job passed to processor is the original detached one, but that's OK
                # since processor shouldn't modify the job object directly
                result: ProcessingResult = self.processor.process(job)

                # Check if processing succeeded
                if result.is_error:
                    error_msg = result.error or "Processing failed"

                    # Update entity with error status (within same transaction)
                    self.processor.update_entity_after_processing(entity_id, result, session=session)

                    # Mark job as failed (within same transaction)
                    fresh_job.mark_failed(error_msg)
                    session.add(fresh_job)

                    # Commit all changes atomically
                    session.commit()

                    logger.error(f"Processing failed for {job_id}: {error_msg}")
                    return False

                # Extract diagnostics from ProcessingResult and serialize for storage
                # Validate diagnostics are proper Pydantic models before serialization
                if result.system_diagnostics and not hasattr(result.system_diagnostics, 'model_dump'):
                    raise ValueError(f"system_diagnostics must be a Pydantic model with model_dump() method, got {type(result.system_diagnostics)}")
                if result.entity_diagnostics and not hasattr(result.entity_diagnostics, 'model_dump'):
                    raise ValueError(f"entity_diagnostics must be a Pydantic model with model_dump() method, got {type(result.entity_diagnostics)}")

                system_diagnostics = result.system_diagnostics.model_dump() if result.system_diagnostics else {}
                entity_diagnostics = result.entity_diagnostics.model_dump() if result.entity_diagnostics else None

                # Update entity with processing results (within same transaction)
                self.processor.update_entity_after_processing(entity_id, result, session=session)

                # Mark job as completed with structured diagnostics (within same transaction)
                fresh_job.mark_completed(system_diagnostics, entity_diagnostics)
                session.add(fresh_job)

                # Commit all changes atomically (entity + job)
                session.commit()

                processing_time = time.time() - start_time
                self.jobs_processed += 1
                self.total_processing_time += processing_time

                logger.info(f"Worker {self.worker_id} completed {job_id} in {processing_time:.1f}s")
                return True

        except Exception as e:
            processing_time = time.time() - start_time
            error_msg = f"Processing error after {processing_time:.1f}s: {str(e)}"

            # Handle failure in separate transaction (previous one may have been rolled back)
            try:
                with Session(self.db.engine) as session:
                    fresh_job = session.get(ProcessingJob, job_id)
                    if fresh_job:
                        fresh_job.mark_failed(error_msg)
                        session.add(fresh_job)
                        session.commit()
            except Exception as commit_error:
                logger.error(f"Failed to mark job {job_id} as failed: {commit_error}")

            self.jobs_failed += 1
            logger.error(f"Worker {self.worker_id} failed {job_id}: {error_msg}")
            return False

    def _work_loop(self) -> None:
        """
        Main worker loop (runs in background thread).

        This should not be called directly - use start() instead.
        """
        logger.info(f"Worker {self.worker_id} work loop started")

        while self.is_running:
            try:
                # Get next job ID from router (with timeout to check if we should stop)
                router = get_queue_router()

                job_id = router.get_next_job(self.queue_name)

                if job_id is None:
                    # No jobs available, sleep briefly
                    time.sleep(1.0)
                    continue

                # Process the job by ID (avoids detached object issues)
                success = self.process_job_by_id(job_id)

                # Record result in router statistics
                router.record_job_processed(self.queue_name, success)

            except Exception as e:
                logger.error(f"Worker {self.worker_id} work loop error: {e}")
                time.sleep(5.0)  # Back off on errors

        logger.info(f"Worker {self.worker_id} work loop ended")

    def get_status(self) -> Dict[str, Any]:
        """Get worker status information."""
        uptime = time.time() - self.started_at if self.started_at else 0

        # CLAUDE TODO: We should have a model for this
        return {
            "worker_id": self.worker_id,
            "queue_name": self.queue_name,
            "is_running": self.is_running,
            "current_job_id": self.current_job.job_id if self.current_job else None,
            "current_entity_id": self.current_job.entity_id if self.current_job else None,
            "jobs_processed": self.jobs_processed,
            "jobs_failed": self.jobs_failed,
            "success_rate": (self.jobs_processed / max(1, self.jobs_processed + self.jobs_failed)),
            "total_processing_time": self.total_processing_time,
            "average_processing_time": (self.total_processing_time / max(1, self.jobs_processed)),
            "uptime_seconds": uptime,
        }

    def is_healthy(self) -> bool:
        """Check if worker is healthy and responsive."""
        if not self.is_running:
            return False

        # Check if thread is alive
        if not self.thread or not self.thread.is_alive():
            return False

        # Could add more health checks here (e.g., stuck job detection)

        return True