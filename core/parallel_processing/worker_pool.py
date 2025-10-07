"""
Worker pool management for parallel processing queues.

Manages collections of workers for each queue type (fast/rich)
with health monitoring, automatic restarts, and load balancing.
"""

import logging
import threading
import time
from typing import Dict, List, Optional
from .worker import ProcessingWorker
from core.models.job import ProcessingJob
from .queue_definitions import get_queue_definition, get_available_queues

logger = logging.getLogger(__name__)


class WorkerPool:
    """
    Manages a pool of workers for a specific queue.

    Handles worker lifecycle, health monitoring, and job distribution
    for either fast or rich processing queues.
    """

    def __init__(self, queue_name: str):
        """
        Initialize worker pool.

        Args:
            queue_name: Queue type ("fast" or "rich")
        """
        self.queue_name = queue_name
        self.queue_def = get_queue_definition(queue_name)
        self.num_workers = self.queue_def["workers"]

        # Worker management
        self.workers: List[ProcessingWorker] = []
        self.worker_lock = threading.Lock()
        self.is_running = False

        # Health monitoring
        self.health_check_interval = 60  # Check worker health every minute
        self.health_thread: Optional[threading.Thread] = None

        # Create workers but don't start them yet
        self._create_workers()

        logger.info(f"Worker pool for {queue_name} initialized with {self.num_workers} workers")

    def _create_workers(self) -> None:
        """Create worker instances."""
        self.workers = []
        for i in range(self.num_workers):
            worker_id = f"{self.queue_name}-{i}"
            worker = ProcessingWorker(worker_id, self.queue_name)
            self.workers.append(worker)

    def start(self) -> None:
        """Start all workers in the pool."""
        if self.is_running:
            logger.warning(f"Worker pool {self.queue_name} already running")
            return

        self.is_running = True

        with self.worker_lock:
            # Start all workers
            for worker in self.workers:
                try:
                    worker.start()
                except Exception as e:
                    logger.error(f"Failed to start worker {worker.worker_id}: {e}")

            # Start health monitoring
            self.health_thread = threading.Thread(
                target=self._health_monitor_loop,
                name=f"HealthMonitor-{self.queue_name}",
                daemon=True
            )
            self.health_thread.start()

        logger.info(f"Worker pool {self.queue_name} started with {len(self.workers)} workers")

    def stop(self, timeout: float = 30.0) -> None:
        """
        Stop all workers gracefully.

        Args:
            timeout: Maximum time to wait for workers to stop
        """
        if not self.is_running:
            return

        logger.info(f"Stopping worker pool {self.queue_name}...")
        self.is_running = False

        with self.worker_lock:
            # Stop all workers
            for worker in self.workers:
                try:
                    worker.stop()
                except Exception as e:
                    logger.error(f"Error stopping worker {worker.worker_id}: {e}")

        # Stop health monitoring
        if self.health_thread and self.health_thread.is_alive():
            self.health_thread.join(timeout=5.0)

        logger.info(f"Worker pool {self.queue_name} stopped")

    def get_pool_status(self) -> Dict[str, any]:
        """Get status of entire worker pool."""
        with self.worker_lock:
            worker_statuses = [worker.get_status() for worker in self.workers]

        # Aggregate statistics
        total_processed = sum(w["jobs_processed"] for w in worker_statuses)
        total_failed = sum(w["jobs_failed"] for w in worker_statuses)
        running_count = sum(1 for w in worker_statuses if w["is_running"])
        healthy_count = sum(1 for worker in self.workers if worker.is_healthy())

        active_jobs = [
            {"worker_id": w["worker_id"], "job_id": w["current_job_id"], "entity_id": w["current_entity_id"]}
            for w in worker_statuses
            if w["current_job_id"]
        ]

        return {
            "queue_name": self.queue_name,
            "pool_running": self.is_running,
            "total_workers": len(self.workers),
            "running_workers": running_count,
            "healthy_workers": healthy_count,
            "total_jobs_processed": total_processed,
            "total_jobs_failed": total_failed,
            "success_rate": total_processed / max(1, total_processed + total_failed),
            "active_jobs": active_jobs,
            "worker_details": worker_statuses,
        }

    def get_available_worker_count(self) -> int:
        """Get number of workers that are idle and available."""
        with self.worker_lock:
            available = sum(
                1 for worker in self.workers
                if worker.is_running and worker.current_job is None and worker.is_healthy()
            )
        return available

    def get_utilization(self) -> float:
        """Get pool utilization as percentage (0.0 to 1.0)."""
        if not self.workers:
            return 0.0

        with self.worker_lock:
            active_workers = sum(1 for worker in self.workers if worker.current_job is not None)

        return active_workers / len(self.workers)

    def _health_monitor_loop(self) -> None:
        """Monitor worker health and restart unhealthy workers."""
        logger.info(f"Health monitor started for {self.queue_name} pool")

        while self.is_running:
            try:
                time.sleep(self.health_check_interval)

                if not self.is_running:
                    break

                self._check_and_restart_unhealthy_workers()

            except Exception as e:
                logger.error(f"Health monitor error for {self.queue_name}: {e}")

        logger.info(f"Health monitor stopped for {self.queue_name} pool")

    def _check_and_restart_unhealthy_workers(self) -> None:
        """Check worker health and restart any that are unhealthy."""
        with self.worker_lock:
            for i, worker in enumerate(self.workers):
                if not worker.is_healthy():
                    logger.warning(f"Worker {worker.worker_id} is unhealthy, restarting...")

                    try:
                        # Stop the unhealthy worker
                        worker.stop()

                        # Create a replacement worker
                        new_worker_id = f"{self.queue_name}-{i}"
                        new_worker = ProcessingWorker(new_worker_id, self.queue_name)

                        # Start the new worker
                        new_worker.start()

                        # Replace in the list
                        self.workers[i] = new_worker

                        logger.info(f"Successfully restarted worker as {new_worker_id}")

                    except Exception as e:
                        logger.error(f"Failed to restart worker {worker.worker_id}: {e}")

    def force_restart_worker(self, worker_id: str) -> bool:
        """
        Manually restart a specific worker.

        Args:
            worker_id: ID of worker to restart

        Returns:
            True if worker was found and restarted, False otherwise
        """
        with self.worker_lock:
            for i, worker in enumerate(self.workers):
                if worker.worker_id == worker_id:
                    logger.info(f"Force restarting worker {worker_id}")

                    try:
                        # Stop the worker
                        worker.stop()

                        # Create replacement
                        new_worker = ProcessingWorker(worker_id, self.queue_name)
                        new_worker.start()

                        # Replace in list
                        self.workers[i] = new_worker

                        logger.info(f"Successfully force restarted {worker_id}")
                        return True

                    except Exception as e:
                        logger.error(f"Failed to force restart {worker_id}: {e}")
                        return False

        logger.warning(f"Worker {worker_id} not found for restart")
        return False

    def get_worker_by_id(self, worker_id: str) -> Optional[ProcessingWorker]:
        """Get worker by ID."""
        with self.worker_lock:
            for worker in self.workers:
                if worker.worker_id == worker_id:
                    return worker
        return None


class WorkerPoolManager:
    """
    Manages multiple worker pools (fast and rich).

    Coordinates between different queue types and provides
    unified interface for pool management.
    """

    def __init__(self):
        """Initialize all worker pools from queue definitions."""
        # Create pools for all defined queues
        self.pools: Dict[str, WorkerPool] = {}
        for queue_name in get_available_queues():
            self.pools[queue_name] = WorkerPool(queue_name)

        logger.info("Worker pool manager initialized")

    def start_all_pools(self) -> None:
        """Start all worker pools."""
        for pool_name, pool in self.pools.items():
            try:
                pool.start()
            except Exception as e:
                logger.error(f"Failed to start pool {pool_name}: {e}")

        logger.info("All worker pools started")

    def stop_all_pools(self, timeout: float = 30.0) -> None:
        """Stop all worker pools."""
        for pool_name, pool in self.pools.items():
            try:
                pool.stop(timeout)
            except Exception as e:
                logger.error(f"Failed to stop pool {pool_name}: {e}")

        logger.info("All worker pools stopped")

    def get_pool(self, queue_name: str) -> Optional[WorkerPool]:
        """Get worker pool by queue name."""
        return self.pools.get(queue_name)

    def get_all_pool_statuses(self) -> Dict[str, Dict]:
        """Get status of all worker pools."""
        return {name: pool.get_pool_status() for name, pool in self.pools.items()}

    def get_system_utilization(self) -> Dict[str, float]:
        """Get utilization across all pools."""
        return {name: pool.get_utilization() for name, pool in self.pools.items()}

    def get_total_capacity(self) -> Dict[str, int]:
        """Get total worker capacity by queue."""
        return {name: len(pool.workers) for name, pool in self.pools.items()}

    def get_available_capacity(self) -> Dict[str, int]:
        """Get available worker capacity by queue."""
        return {name: pool.get_available_worker_count() for name, pool in self.pools.items()}


# Singleton instance
_pool_manager: Optional[WorkerPoolManager] = None


def get_worker_pool_manager() -> WorkerPoolManager:
    """Get singleton worker pool manager."""
    global _pool_manager
    if _pool_manager is None:
        _pool_manager = WorkerPoolManager()
    return _pool_manager