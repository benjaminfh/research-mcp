"""
Central configuration module for local-mcp.
Handles environment variables and provides consistent paths across the application.
"""

import os
from pathlib import Path
from dotenv import load_dotenv
import logging
import sys
from typing import List, Tuple

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# Load .env file FIRST, before any configuration variables are set
# This ensures environment variables are available when module-level variables are initialized
_project_root = Path(__file__).parent.parent
_env_path = _project_root / '.env'
if _env_path.exists():
    load_dotenv(dotenv_path=_env_path)
    logger.info(f"Loaded .env file from {_env_path}")

    # For local dev, also load server env file for service configs
    # Local .env takes precedence (override=False) for things like paths
    if os.getenv('ENVIRONMENT') != 'prod':
        _server_env_path = _project_root / 'deploy' / '.env.server'
        if _server_env_path.exists():
            load_dotenv(dotenv_path=_server_env_path, override=False)
            logger.info(f"Loaded .env.server file from {_server_env_path} (ENVIRONMENT={os.getenv('ENVIRONMENT')})")


def get_env_path(env_var: str, default: str = None) -> Path:
    """
    Get a path from environment variable with support for ~ expansion.

    Args:
        env_var: Environment variable name
        default: Default path if env var not set (None to require the variable)

    Returns:
        Resolved Path object

    Raises:
        ValueError: If env var is not set and no default provided
    """
    path_str = os.getenv(env_var, default)
    if path_str is None:
        raise ValueError(f"Environment variable {env_var} is not set. Please configure this in your .env file.")
    # Expand ~ to home directory
    if path_str.startswith("~"):
        path_str = os.path.expanduser(path_str)
    return Path(path_str)


# Storage paths - simplified since we always use absolute paths
STORAGE_BASE = get_env_path("MCP_STORAGE_BASE")
STORAGE_BASE.mkdir(parents=True, exist_ok=True)

PROCESSED_DIR = STORAGE_BASE / "processed"
PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_PATH = get_env_path("DATABASE_PATH")
DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

# Legacy compatibility - point old DOWNLOAD_DIR to new storage base
DOWNLOAD_DIR = STORAGE_BASE

# ============================================
# Configuration Validation
# ============================================


class ConfigValidator:
    """Validates configuration and environment variables at startup."""

    # Critical configurations that MUST be present
    REQUIRED_CONFIGS = [
        "MIRROR_URLS",     # Required for PDF mirror functionality
        "OPENALEX_EMAIL",  # Polite to include for OpenAlex
        "S2_API_KEY",      # Better rate limits for Semantic Scholar
    ]

    # Optional but recommended configurations
    RECOMMENDED_CONFIGS = []

    # API keys that should be validated if present
    API_KEYS = [
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GOOGLE_API_KEY",
        "PERPLEXITY_API_KEY",
        "S2_API_KEY",
    ]

    # Storage paths that should be validated
    STORAGE_PATHS = [
        "MCP_STORAGE_BASE",
        "DATABASE_PATH",
    ]

    @classmethod
    def validate_startup(cls) -> Tuple[bool, List[str], List[str]]:
        """
        Validate configuration at startup.

        Returns:
            Tuple of (success, errors, warnings)
        """
        errors = []
        warnings = []

        # .env file should already be loaded at module import time
        # Just verify it exists
        if not _env_path.exists():
            errors.append(f".env file not found at {_env_path}")
            errors.append("  Create one by copying .env.example: cp .env.example .env")
            return False, errors, warnings

        # Check required configurations
        for config in cls.REQUIRED_CONFIGS:
            value = os.environ.get(config, "").strip()
            if not value:
                errors.append(f"Required config '{config}' is not set in .env")
            elif config == "MIRROR_URLS":
                # Validate mirrors format
                mirrors = [m.strip() for m in value.split(",") if m.strip()]
                if not mirrors:
                    errors.append(f"{config} is set but contains no valid mirrors")
                else:
                    # Check that mirrors look like URLs
                    for mirror in mirrors:
                        if not mirror.startswith(("http://", "https://")):
                            warnings.append(f"Mirror '{mirror}' doesn't look like a valid URL")

        # Check recommended configurations
        for config in cls.RECOMMENDED_CONFIGS:
            value = os.environ.get(config, "").strip()
            if not value:
                warnings.append(f"Recommended config '{config}' is not set")

        # Validate API keys format (basic check)
        for key_name in cls.API_KEYS:
            value = os.environ.get(key_name, "").strip()
            if value:
                # Basic validation - check length and prefix
                if key_name == "OPENAI_API_KEY" and not value.startswith("sk-"):
                    warnings.append(f"{key_name} doesn't start with expected 'sk-' prefix")
                elif key_name == "ANTHROPIC_API_KEY" and not value.startswith("sk-"):
                    warnings.append(f"{key_name} doesn't start with expected 'sk-' prefix")
                elif len(value) < 20:
                    warnings.append(f"{key_name} seems too short to be valid")

        # Check storage paths
        storage_base = os.environ.get("MCP_STORAGE_BASE")
        storage_base = os.path.expanduser(storage_base)

        if not os.path.isabs(storage_base) and not storage_base.startswith("~"):
            warnings.append(f"MCP_STORAGE_BASE should be an absolute path or start with ~")

        # Return results
        success = len(errors) == 0
        return success, errors, warnings

    @classmethod
    def print_validation_report(cls) -> bool:
        """
        Print a formatted validation report and return success status.

        Returns:
            True if validation passed, False otherwise
        """
        print("\n" + "="*60)
        print("CONFIGURATION VALIDATION")
        print("="*60)

        success, errors, warnings = cls.validate_startup()

        if errors:
            print("\nERRORS (must be fixed):")
            for error in errors:
                print(f"  {error}")

        if warnings:
            print("\nWARNINGS (recommended to fix):")
            for warning in warnings:
                print(f"  {warning}")

        if success:
            print("\nConfiguration validation PASSED")
            if warnings:
                print(f"   ({len(warnings)} warning{'s' if len(warnings) > 1 else ''} - see above)")
        else:
            print("\nConfiguration validation FAILED")
            print(f"   Fix the {len(errors)} error{'s' if len(errors) > 1 else ''} above before continuing")

        print("="*60 + "\n")

        return success

    @classmethod
    def require_valid_config(cls, exit_on_error: bool = True) -> bool:
        """
        Validate configuration and optionally exit if invalid.

        Args:
            exit_on_error: If True, exit the program on validation failure

        Returns:
            True if valid, False otherwise (only if exit_on_error=False)
        """
        is_valid = cls.print_validation_report()

        if not is_valid and exit_on_error:
            print("🛑 Exiting due to configuration errors.\n")
            sys.exit(1)

        return is_valid


def validate_config_startup(exit_on_error: bool = True) -> bool:
    """
    Convenience function to validate configuration at startup.

    Args:
        exit_on_error: If True, exit the program on validation failure

    Returns:
        True if valid, False otherwise
    """
    return ConfigValidator.require_valid_config(exit_on_error)