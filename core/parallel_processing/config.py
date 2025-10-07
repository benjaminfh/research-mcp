"""
Basic configuration for parallel processing system.

Queue-specific settings are now handled by the factory pattern
in queue_definitions.py. This file contains only system-wide settings.
"""

# Global processing settings
PARALLEL_PROCESSING_CONFIG = {
    "database_lock_timeout": 0.1,        # 100ms wait for paper locks
    "health_check_interval": 60,         # Check worker health every minute
    "worker_restart_delay": 5,           # Wait 5s before restarting failed workers
    "max_job_retries": 3,                # Maximum retries for failed jobs
    "job_cleanup_interval": 3600,        # Clean up old jobs every hour
    "version_retention_days": 30,        # Keep processing versions for 30 days
}

# Database settings for job persistence
JOB_STORE_CONFIG = {
    "cleanup_completed_after": 86400,   # Clean up completed jobs after 24 hours
    "cleanup_failed_after": 604800,     # Keep failed jobs for 7 days (debugging)
    "max_retries": 3,                   # Maximum retry attempts for failed jobs
    "retry_backoff": [60, 300, 900],    # Retry delays: 1min, 5min, 15min
}

# Recovery and error handling
RECOVERY_CONFIG = {
    "startup_cleanup": True,            # Enable startup garbage collection
    "mark_processing_as_failed": True,  # Mark PROCESSING jobs as FAILED on startup
    "worker_health_check_interval": 60, # Check worker health every minute
    "dead_worker_timeout": 120,         # Consider worker dead after 2 minutes
}

# Monitoring and observability settings
METRICS_CONFIG = {
    "enabled": True,
    "collection_interval": 30,          # Collect metrics every 30 seconds
    "retention_period": 86400,          # Keep metrics for 24 hours
    "percentiles": [50, 95, 99],        # Track these percentiles for timing
    "success_rate_window": 100,         # Calculate success rate over last 100 jobs
}


# Deprecated functions - use queue_definitions.py instead
def get_queue_config(job_type):
    """DEPRECATED: Use queue_definitions.py instead."""
    del job_type  # Unused parameter
    raise DeprecationWarning(
        "get_queue_config() is deprecated. "
        "Use queue_definitions.get_queue_definition() instead."
    )


def get_processing_config(job_type):
    """DEPRECATED: Use queue_definitions.py instead."""
    del job_type  # Unused parameter
    raise DeprecationWarning(
        "get_processing_config() is deprecated. "
        "Processors now get configuration from queue_definitions.py"
    )


def get_queue_name(job_type):
    """DEPRECATED: Use queue_definitions.py instead."""
    del job_type  # Unused parameter
    raise DeprecationWarning(
        "get_queue_name() is deprecated. "
        "Use job_type.value directly or queue_definitions.py"
    )


def validate_config():
    """Basic configuration validation."""
    # Validate basic settings are reasonable
    if PARALLEL_PROCESSING_CONFIG["database_lock_timeout"] <= 0:
        raise ValueError("database_lock_timeout must be positive")

    if PARALLEL_PROCESSING_CONFIG["health_check_interval"] <= 0:
        raise ValueError("health_check_interval must be positive")

    if RECOVERY_CONFIG["dead_worker_timeout"] <= 0:
        raise ValueError("dead_worker_timeout must be positive")

    # Additional validation happens in queue_definitions.py


# Validate on import
validate_config()