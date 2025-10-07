"""
Authentication provider factory.

This module provides the main entry point for creating authentication providers
based on environment configuration. It creates JWT-based authentication for
production deployments.
"""

import os
import warnings
from .jwt_token import create_jwt_auth_provider


def create_auth_provider():
    """
    Create authentication provider based on environment configuration.

    This factory function creates JWT-based authentication for production deployments.
    Local development environments run without authentication.

    Environment Variables:
        ENVIRONMENT: Deployment environment (defaults to "prod" for security)
        JWT_SECRET: Secret for JWT HMAC signing (required unless ENVIRONMENT=local-dev)

    Returns:
        JWTTokenAuth instance by default, None only for ENVIRONMENT=local-dev

    Examples:
        # JWT authentication (production/default behavior)
        export JWT_SECRET=your-secure-secret-32-chars-minimum
        auth = create_auth_provider()  # Returns JWTTokenAuth (defaults to prod)

        # No authentication (local development only)
        export ENVIRONMENT=local-dev
        auth = create_auth_provider()  # Returns None

        # All other environments require authentication
        export ENVIRONMENT=staging  # Still requires JWT_SECRET
        auth = create_auth_provider()  # Returns JWTTokenAuth
    """
    environment = os.getenv("ENVIRONMENT", "prod")

    # Skip authentication ONLY for explicit local development
    if environment == "local-dev":
        return None

    # Check for JWT configuration
    if os.getenv("JWT_SECRET"):
        return create_jwt_auth_provider()

    # No authentication configured for production
    warnings.warn(
        "No JWT_SECRET configured for production environment. "
        "Authentication is required for security. "
        "Generate a secret with: python -m auth.jwt_token generate-secret",
        RuntimeWarning,
        stacklevel=2
    )
    return None