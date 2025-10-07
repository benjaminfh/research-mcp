"""
Authentication module for MCP servers.

This module provides JWT-based authentication capabilities for FastMCP servers
with environment-based provider selection.

Main entry points:
    create_auth_provider(): Factory function for creating auth providers
    JWTTokenAuth: JWT-based authentication class
"""

from .factory import create_auth_provider
from .jwt_token import JWTTokenAuth, create_jwt_auth_provider

__all__ = [
    "create_auth_provider",
    "JWTTokenAuth",
    "create_jwt_auth_provider"
]