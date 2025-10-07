"""
Queue router for directing jobs to appropriate processing queues.

Routes processing jobs to fast or rich queues based on job type,
with load balancing and queue health checking.
"""

import logging
import threading
from typing import Dict, List, Optional
from collections import deque
from core.models.job import ProcessingJob
from core.models.enums import JobType, JobStatus
from .queue_definitions import get_available_queues, get_queue_definition, get_total_workers

logger = logging.getLogger(__name__)


class QueueRouter:
    """
    Routes processing jobs to appropriate queues based on job type.

    Maintains separate in-memory queues for fast and rich processing,
    with basic load balancing and queue health monitoring.
    """

    def __init__(self):
        # Create in-memory job queues for each defined queue
        self.queues: Dict[str, deque] = {}
        self.stats: Dict[str, Dict[str, int]] = {}
        self.max_queue_depths: Dict[str, int] = {}

        # Thread synchronization for atomic queue operations
        self._queue_lock = threading.Lock()

        for queue_name in get_available_queues():
            self.queues[queue_name] = deque()
            self.stats[queue_name] = {"submitted": 0, "processed": 0, "failed": 0}

            # Calculate max queue depth: workers * reasonable jobs per worker
            queue_def = get_queue_definition(queue_name)
            max_jobs_per_worker = 10  # Reasonable default
            self.max_queue_depths[queue_name] = queue_def["workers"] * max_jobs_per_worker

        logger.info(f"Queue router initialized with max depths: {self.max_queue_depths}")

    def route_job(self, job: ProcessingJob) -> bool:
        """
        Route a job to the appropriate queue.

        Args:
            job: Processing job to route

        Returns:
            True if job was successfully queued, False if queue is full

        Raises:
            ValueError: If job type is not supported
        """
        # Validate job state before routing
        if job.status != JobStatus.QUEUED:
            raise ValueError(f"Only QUEUED jobs can be routed, got job {job.job_id} with status {job.status.value}")

        # Determine target queue
        queue_name = job.job_type.value  # Job type enum value is the queue name

        if queue_name not in self.queues:
            raise ValueError(f"Unsupported queue: {queue_name} for job type {job.job_type}")

        # Atomic check-and-insert to prevent TOCTOU race condition
        with self._queue_lock:
            # Check queue capacity inside the lock
            current_depth = len(self.queues[queue_name])
            max_depth = self.max_queue_depths.get(queue_name, 0)

            if current_depth >= max_depth:
                logger.warning(f"Queue {queue_name} is full ({current_depth}/{max_depth}), rejecting job {job.job_id}")
                return False

            # Add job ID to appropriate queue (not the whole object)
            self.queues[queue_name].append(job.job_id)
            self.stats[queue_name]["submitted"] += 1

        logger.info(f"Routed job {job.job_id} ({job.job_type.value}) to {queue_name} queue")
        return True

    def get_next_job(self, queue_name: str) -> Optional[str]:
        """
        Get the next job ID from a specific queue (FIFO).

        Args:
            queue_name: Name of queue to get job from ("fast" or "rich")

        Returns:
            Next job ID in queue or None if queue is empty
        """
        if queue_name not in self.queues:
            raise ValueError(f"Unknown queue: {queue_name}")

        with self._queue_lock:
            queue = self.queues[queue_name]
            if not queue:
                return None

            job_id = queue.popleft()
            logger.debug(f"Dequeued job {job_id} from {queue_name} queue")
            return job_id

    def get_queue_depth(self, queue_name: str) -> int:
        """Get current number of jobs waiting in queue."""
        if queue_name not in self.queues:
            return 0
        with self._queue_lock:
            return len(self.queues[queue_name])

    def get_all_queue_depths(self) -> Dict[str, int]:
        """Get depths of all queues."""
        with self._queue_lock:
            return {name: len(queue) for name, queue in self.queues.items()}

    def is_queue_full(self, queue_name: str) -> bool:
        """Check if queue has reached capacity."""
        current_depth = self.get_queue_depth(queue_name)
        max_depth = self.max_queue_depths.get(queue_name, 0)
        return current_depth >= max_depth

    def get_queue_stats(self) -> Dict[str, Dict[str, int]]:
        """Get statistics for all queues."""
        stats = self.stats.copy()

        # Add current queue depths
        for queue_name in stats:
            stats[queue_name]["current_depth"] = self.get_queue_depth(queue_name)
            stats[queue_name]["max_depth"] = self.max_queue_depths.get(queue_name, 0)

        return stats

    def clear_queue(self, queue_name: str) -> int:
        """
        Clear all jobs from a queue.

        Args:
            queue_name: Queue to clear

        Returns:
            Number of jobs that were cleared
        """
        if queue_name not in self.queues:
            return 0

        cleared_count = len(self.queues[queue_name])
        self.queues[queue_name].clear()

        logger.info(f"Cleared {cleared_count} jobs from {queue_name} queue")
        return cleared_count

    def clear_all_queues(self) -> Dict[str, int]:
        """
        Clear all queues.

        Returns:
            Dictionary mapping queue names to number of cleared jobs
        """
        cleared = {}
        for queue_name in self.queues:
            cleared[queue_name] = self.clear_queue(queue_name)
        return cleared

    def record_job_processed(self, queue_name: str, success: bool) -> None:
        """
        Record that a job was processed (for statistics).

        Args:
            queue_name: Which queue the job came from
            success: Whether job completed successfully
        """
        if queue_name in self.stats:
            if success:
                self.stats[queue_name]["processed"] += 1
            else:
                self.stats[queue_name]["failed"] += 1

    def can_accept_job(self, job_type: JobType) -> bool:
        """
        Check if the system can accept a new job of given type.

        Args:
            job_type: Type of job to check capacity for

        Returns:
            True if job can be accepted, False if queues are full
        """
        queue_name = job_type.value  # Job type enum value is the queue name
        return not self.is_queue_full(queue_name)

    def get_recommended_queue_for_load_balancing(self) -> Optional[str]:
        """
        Get queue name that could use more work (simple load balancing).

        Returns:
            Queue name with lowest utilization, or None if all are full
        """
        utilizations = {}

        for queue_name in self.queues:
            current = self.get_queue_depth(queue_name)
            max_depth = self.max_queue_depths[queue_name]

            if max_depth > 0:
                utilizations[queue_name] = current / max_depth
            else:
                utilizations[queue_name] = 1.0  # Treat as full if no capacity

        # Find queue with lowest utilization
        if not utilizations:
            return None

        min_util_queue = min(utilizations.items(), key=lambda x: x[1])

        # Only recommend if not completely full
        if min_util_queue[1] < 1.0:
            return min_util_queue[0]

        return None

    def get_health_summary(self) -> Dict[str, any]:
        """Get overall health summary of queue system."""
        total_queued = sum(self.get_queue_depth(q) for q in self.queues)
        total_capacity = sum(self.max_queue_depths.values())

        return {
            "total_queued_jobs": total_queued,
            "total_capacity": total_capacity,
            "utilization_percent": (total_queued / total_capacity * 100) if total_capacity > 0 else 0,
            "queue_depths": self.get_all_queue_depths(),
            "can_accept_fast": self.can_accept_job(JobType.FAST_TEXT),
            "can_accept_rich": self.can_accept_job(JobType.RICH_CONTENT),
            "recommended_queue": self.get_recommended_queue_for_load_balancing(),
            "stats": self.get_queue_stats(),
        }


# Singleton instance for global access
_router_instance: Optional[QueueRouter] = None


def get_queue_router() -> QueueRouter:
    """Get singleton queue router instance."""
    global _router_instance
    if _router_instance is None:
        _router_instance = QueueRouter()
    return _router_instance