"""
JWT-based authentication for FastMCP servers with HMAC signing.

This module provides secure JWT token generation and validation using HMAC
signatures, designed for self-contained deployments with no external dependencies.
"""

import os
import sys
import json
import time
import secrets
from typing import Dict, Any, Optional, List
from pathlib import Path
from fastmcp.server.auth.providers.jwt import JWTVerifier
import jwt


class JWTTokenAuth(JWTVerifier):
    """JWT-based authentication using HMAC signatures for self-contained deployment."""

    def __init__(self):
        """Initialize JWT authentication with HMAC secret from environment."""
        secret = os.getenv("JWT_SECRET")
        if not secret:
            raise ValueError("JWT_SECRET environment variable is required for JWT authentication")

        if len(secret) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters for security")

        # Initialize parent JWTVerifier with HMAC configuration
        super().__init__(
            public_key=secret,  # For HMAC, this is the shared secret
            algorithm=os.getenv("JWT_ALGORITHM", "HS256"),
            issuer=os.getenv("JWT_ISSUER", "research-mcp"),
            audience=os.getenv("JWT_AUDIENCE", "mcp-api")
        )


def create_jwt_auth_provider():
    """
    Create JWT authentication provider based on environment.

    Returns:
        JWTTokenAuth instance if JWT_SECRET is set, None otherwise.
    """
    if os.getenv("JWT_SECRET"):
        return JWTTokenAuth()
    return None


def generate_jwt_secret(length: int = 64) -> str:
    """
    Generate a secure random secret for JWT HMAC signing.

    Args:
        length: Number of bytes for the secret (default 64 = 512 bits)

    Returns:
        A URL-safe base64-encoded secret string
    """
    return secrets.token_urlsafe(length)


def generate_jwt_token(
    client_id: str,
    secret: Optional[str] = None,
    expiry_days: int = 90,
    scopes: Optional[List[str]] = None
) -> str:
    """
    Generate a JWT token for the given client.

    Args:
        client_id: Unique identifier for the client
        secret: JWT secret (uses JWT_SECRET env var if not provided)
        expiry_days: Number of days until token expires
        scopes: List of scopes/permissions for the token

    Returns:
        Signed JWT token string
    """

    if secret is None:
        secret = os.getenv("JWT_SECRET")
        if not secret:
            raise ValueError("JWT_SECRET environment variable is required")

    if scopes is None:
        scopes = ["read", "write"]

    now = time.time()
    payload = {
        "sub": client_id,  # Subject (client identifier)
        "iss": os.getenv("JWT_ISSUER", "research-mcp"),  # Issuer
        "aud": os.getenv("JWT_AUDIENCE", "mcp-api"),  # Audience
        "iat": int(now),  # Issued at
        "exp": int(now + (expiry_days * 86400)),  # Expiration
        "scopes": scopes,  # Permissions
        "client_type": "api_client"
    }

    algorithm = os.getenv("JWT_ALGORITHM", "HS256")
    return jwt.encode(payload, secret, algorithm=algorithm)


def verify_jwt_token(token: str, secret: Optional[str] = None) -> Dict[str, Any]:
    """
    Verify and decode a JWT token.

    Args:
        token: JWT token string to verify
        secret: JWT secret (uses JWT_SECRET env var if not provided)

    Returns:
        Decoded token payload if valid

    Raises:
        jwt.InvalidTokenError: If token is invalid, expired, or malformed
    """

    if secret is None:
        secret = os.getenv("JWT_SECRET")
        if not secret:
            raise ValueError("JWT_SECRET environment variable is required")

    algorithm = os.getenv("JWT_ALGORITHM", "HS256")
    issuer = os.getenv("JWT_ISSUER", "research-mcp")
    audience = os.getenv("JWT_AUDIENCE", "mcp-api")

    return jwt.decode(
        token,
        secret,
        algorithms=[algorithm],
        issuer=issuer,
        audience=audience
    )


def get_token_metadata_file() -> Path:
    """Get path to token metadata file for tracking active tokens."""
    storage_base = os.getenv("MCP_STORAGE_BASE", os.path.expanduser("~/.local/share/research-mcp"))
    storage_path = Path(storage_base)
    storage_path.mkdir(parents=True, exist_ok=True)
    return storage_path / "jwt_tokens.json"


def save_token_metadata(client_id: str, token_info: Dict[str, Any]) -> None:
    """Save token metadata for tracking purposes."""
    metadata_file = get_token_metadata_file()

    # Load existing metadata
    try:
        with open(metadata_file, 'r') as f:
            tokens = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        tokens = {}

    # Add new token info
    tokens[client_id] = {
        "created_at": time.time(),
        "expires_at": token_info.get("exp"),
        "scopes": token_info.get("scopes", []),
        "client_type": token_info.get("client_type", "api_client")
    }

    # Save updated metadata
    with open(metadata_file, 'w') as f:
        json.dump(tokens, f, indent=2)


def list_active_tokens() -> Dict[str, Dict[str, Any]]:
    """List all active (non-expired) tokens."""
    metadata_file = get_token_metadata_file()

    try:
        with open(metadata_file, 'r') as f:
            all_tokens = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}

    # Filter out expired tokens
    now = time.time()
    active_tokens = {}

    for client_id, token_info in all_tokens.items():
        expires_at = token_info.get("expires_at")
        if expires_at is None or expires_at > now:
            active_tokens[client_id] = token_info

    return active_tokens


# Command line interface
def main():
    """Command line interface for JWT token management."""
    if len(sys.argv) < 2:
        print_help()
        return

    command = sys.argv[1]

    if command in ["--help", "-h", "help"]:
        print_help()
    elif command == "generate":
        handle_generate_command()
    elif command == "list":
        handle_list_command()
    elif command == "verify":
        handle_verify_command()
    elif command == "generate-secret":
        handle_generate_secret_command()
    else:
        print(f"Unknown command: {command}")
        print_help()


def print_help():
    """Print command line help."""
    print("JWT Token Management for Research MCP")
    print()
    print("Usage: python -m auth.jwt_token <command> [options]")
    print()
    print("Commands:")
    print("  generate-secret          Generate a new JWT secret")
    print("  generate <client-id>     Generate a new JWT token")
    print("  list                     List all active tokens")
    print("  verify <token>           Verify a JWT token")
    print("  help                     Show this help message")
    print()
    print("Options for generate:")
    print("  --days <N>               Token expiry in days (default: 90)")
    print("  --scopes <scope1,scope2> Comma-separated scopes (default: read,write)")
    print()
    print("Environment Variables:")
    print("  JWT_SECRET               Secret for HMAC signing (required)")
    print("  JWT_ALGORITHM           Algorithm (default: HS256)")
    print("  JWT_ISSUER              Token issuer (default: research-mcp)")
    print("  JWT_AUDIENCE            Token audience (default: mcp-api)")


def handle_generate_secret_command():
    """Handle generate-secret command."""
    secret = generate_jwt_secret()
    print(f"\nGenerated JWT secret:")
    print(f"  {secret}")
    print(f"\nAdd to .env or export:")
    print(f"  JWT_SECRET={secret}")
    print(f"\nThis secret should be kept secure and used for both token generation and validation.")


def handle_generate_command():
    """Handle generate command."""
    if len(sys.argv) < 3:
        print("Error: client-id is required")
        print("Usage: python -m auth.jwt_token generate <client-id> [--days N] [--scopes scope1,scope2]")
        return

    client_id = sys.argv[2]
    expiry_days = 90
    scopes = ["read", "write"]

    # Parse optional arguments
    i = 3
    while i < len(sys.argv):
        if sys.argv[i] == "--days" and i + 1 < len(sys.argv):
            expiry_days = int(sys.argv[i + 1])
            i += 2
        elif sys.argv[i] == "--scopes" and i + 1 < len(sys.argv):
            scopes = [s.strip() for s in sys.argv[i + 1].split(",")]
            i += 2
        else:
            print(f"Unknown option: {sys.argv[i]}")
            return

    try:
        token = generate_jwt_token(client_id, expiry_days=expiry_days, scopes=scopes)

        # Save metadata
        payload = verify_jwt_token(token)
        save_token_metadata(client_id, payload)

        print(f"\nGenerated JWT token for client '{client_id}':")
        print(f"  {token}")
        print(f"\nToken details:")
        print(f"  Client ID: {client_id}")
        print(f"  Expires: {expiry_days} days")
        print(f"  Scopes: {', '.join(scopes)}")
        print(f"\nUse in Authorization header:")
        print(f"  Authorization: Bearer {token}")

    except Exception as e:
        print(f"Error generating token: {e}")


def handle_list_command():
    """Handle list command."""
    try:
        tokens = list_active_tokens()

        if not tokens:
            print("No active tokens found.")
            return

        print(f"\nActive JWT tokens ({len(tokens)}):")
        print()

        for client_id, info in tokens.items():
            created_at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(info["created_at"]))

            if info.get("expires_at"):
                expires_at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(info["expires_at"]))
                days_left = int((info["expires_at"] - time.time()) / 86400)
                expiry_str = f"{expires_at} ({days_left} days remaining)"
            else:
                expiry_str = "Never"

            scopes = ", ".join(info.get("scopes", []))

            print(f"  Client ID: {client_id}")
            print(f"    Created: {created_at}")
            print(f"    Expires: {expiry_str}")
            print(f"    Scopes: {scopes}")
            print()

    except Exception as e:
        print(f"Error listing tokens: {e}")


def handle_verify_command():
    """Handle verify command."""
    if len(sys.argv) < 3:
        print("Error: token is required")
        print("Usage: python -m auth.jwt_token verify <token>")
        return

    token = sys.argv[2]

    try:
        payload = verify_jwt_token(token)

        print(f"\nToken is VALID")
        print(f"\nToken details:")
        print(f"  Subject (client_id): {payload.get('sub')}")
        print(f"  Issuer: {payload.get('iss')}")
        print(f"  Audience: {payload.get('aud')}")
        print(f"  Issued at: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(payload.get('iat')))}")

        if payload.get('exp'):
            expires_at = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(payload.get('exp')))
            days_left = int((payload.get('exp') - time.time()) / 86400)
            print(f"  Expires at: {expires_at} ({days_left} days remaining)")

        if payload.get('scopes'):
            print(f"  Scopes: {', '.join(payload.get('scopes'))}")

    except Exception as e:
        print(f"\nToken is INVALID: {e}")


if __name__ == "__main__":
    main()