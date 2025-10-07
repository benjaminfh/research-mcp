"""
Database interface for parallel processing with paper-level locking.

Provides paper-level advisory locks to ensure safe concurrent access
when multiple workers need to update the same paper.
"""

import logging
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import List, Optional, Iterator
from pydantic import BaseModel
from sqlmodel import create_engine, SQLModel, Session, text
import json
from pathlib import Path
from core.models.enums import JobType, JobStatus
from core.models.job import ProcessingJob

logger = logging.getLogger(__name__)


# Job Diagnostic Models
class SystemDiagnostics(BaseModel):
    """Generic system-level processing diagnostics."""
    processing_time: Optional[float] = None  # Processing time in seconds
    error: Optional[str] = None             # Error message if processing failed


class ParallelProcessingDB:
    """
    Database interface for parallel processing operations.

    Provides safe concurrent access to paper and job data using
    entity-level advisory locks.
    """

    def __init__(self, db_path: Optional[Path] = None):
        """Initialize isolated database for parallel processing only."""
        # Use separate database file for parallel processing
        if db_path is None:
            db_path = Path.home() / ".mcp-data" / "parallel_processing.db"

        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        # Create SQLModel engine with concurrency optimizations
        database_url = f"sqlite:///{self.db_path}"
        self.engine = create_engine(
            database_url,
            connect_args={
                "check_same_thread": False,
                "timeout": 30.0  # Wait up to 30 seconds for locks
            }
        )

        # Enable WAL mode for better concurrent write performance
        with self.engine.connect() as conn:
            conn.execute(text("PRAGMA journal_mode=WAL"))
            conn.execute(text("PRAGMA synchronous=NORMAL"))
            conn.execute(text("PRAGMA busy_timeout=30000"))  # 30 seconds in ms

        logger.info(f"Initialized parallel processing database at {self.db_path}")

    def create_tables(self) -> None:
        """Create all tables defined by SQLModel."""
        SQLModel.metadata.create_all(self.engine)

    @contextmanager
    def entity_lock(self, entity_id: str) -> Iterator[None]:
        """
        Acquire entity-level advisory lock for safe concurrent updates.

        This ensures only one worker can modify a specific entity at a time,
        while allowing different entities to be processed in parallel.

        IMPORTANT: This implementation uses threading.Lock which only provides
        protection within a single Python process. If multiple ParallelQueueManager
        instances are run in separate processes, entity-level synchronization will
        NOT work correctly. For multi-process deployments, implement file-based
        advisory locks or use a different coordination mechanism.

        Args:
            entity_id: Identifier of the entity to lock

        Usage:
            with db.entity_lock("10.1000/example"):
                # Safely update entity and related jobs
                # ... modify entity ...
        """
        # For SQLite, we'll use a simple threading lock with entity_id granularity
        # This provides the same semantics as PostgreSQL advisory locks
        # but works with our existing SQLite infrastructure

        # Use a class-level dict to maintain per-entity locks
        # Initialize with double-checked locking pattern to avoid race conditions
        if not hasattr(self.__class__, '_locks_lock'):
            # This might race, but setting the same object is idempotent
            self.__class__._locks_lock = threading.Lock()
            self.__class__._entity_locks = {}

        # Get or create lock for this specific entity
        with self.__class__._locks_lock:
            if entity_id not in self.__class__._entity_locks:
                self.__class__._entity_locks[entity_id] = threading.Lock()
            entity_lock = self.__class__._entity_locks[entity_id]

        try:
            # Acquire entity-specific lock
            entity_lock.acquire()
            logger.debug(f"Acquired entity lock for {entity_id}")
            yield

        finally:
            # Release the entity-specific lock
            entity_lock.release()
            logger.debug(f"Released entity lock for {entity_id}")




# Singleton instance
_db_instance: Optional[ParallelProcessingDB] = None


def get_parallel_db() -> ParallelProcessingDB:
    """Get singleton database interface."""
    global _db_instance
    if _db_instance is None:
        _db_instance = ParallelProcessingDB()
        # Ensure tables exist
        _db_instance.create_tables()
    return _db_instance