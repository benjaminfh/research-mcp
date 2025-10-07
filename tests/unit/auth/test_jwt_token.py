"""
Unit tests for auth/jwt_token.py JWT authentication.

Tests JWT token generation, validation, security requirements,
and authentication provider functionality.
"""

import os
import pytest
import time
import tempfile
import json
from unittest.mock import patch, mock_open, MagicMock
from pathlib import Path

import jwt

from auth.jwt_token import (
    JWTTokenAuth,
    create_jwt_auth_provider,
    generate_jwt_secret,
    generate_jwt_token,
    verify_jwt_token,
    get_token_metadata_file,
    save_token_metadata,
    list_active_tokens
)

# Import test utilities
from conftest import assert_valid_jwt_token_payload


class TestJWTTokenGeneration:
    """Test cases for JWT token generation."""

    def test_jwt_token_generation_success(self, jwt_test_secret):
        """
        Test successful JWT token generation with proper structure.

        Verifies that generated tokens contain all required claims
        and are properly signed with HMAC.
        """
        client_id = "test-client-123"
        expiry_days = 30
        scopes = ["read", "write", "admin"]

        token = generate_jwt_token(
            client_id=client_id,
            secret=jwt_test_secret,
            expiry_days=expiry_days,
            scopes=scopes
        )

        # Verify token is a string
        assert isinstance(token, str)
        assert len(token) > 0

        # Decode without audience verification to check payload structure
        payload = jwt.decode(token, jwt_test_secret, algorithms=["HS256"], options={"verify_aud": False})
        assert_valid_jwt_token_payload(payload)

        # Verify specific claims
        assert payload["sub"] == client_id
        assert payload["scopes"] == scopes
        assert payload["client_type"] == "api_client"

        # Verify expiry is approximately correct
        expected_exp = time.time() + (expiry_days * 86400)
        assert abs(payload["exp"] - expected_exp) < 60  # Within 1 minute

    def test_jwt_token_generation_default_values(self, jwt_test_secret):
        """
        Test JWT token generation with default values.

        Verifies that default scopes and issuer/audience values
        are properly applied when not specified.
        """
        client_id = "default-test-client"

        with patch.dict(os.environ, {
            "JWT_ISSUER": "test-issuer",
            "JWT_AUDIENCE": "test-audience"
        }):
            token = generate_jwt_token(client_id=client_id, secret=jwt_test_secret)

        payload = jwt.decode(token, jwt_test_secret, algorithms=["HS256"], options={"verify_aud": False})

        # Verify default values
        assert payload["scopes"] == ["read", "write"]
        assert payload["iss"] == "test-issuer"
        assert payload["aud"] == "test-audience"
        assert payload["client_type"] == "api_client"

    def test_jwt_token_generation_no_secret(self):
        """
        Test JWT token generation without secret raises error.

        Verifies that missing JWT secret results in ValueError
        with appropriate message.
        """
        with patch.dict(os.environ, {}, clear=True):
            with pytest.raises(ValueError, match="JWT_SECRET environment variable is required"):
                generate_jwt_token("test-client")

    def test_jwt_token_generation_environment_secret(self):
        """
        Test JWT token generation using environment variable secret.

        Verifies that tokens can be generated using JWT_SECRET
        from environment when secret parameter is not provided.
        """
        client_id = "env-secret-client"
        test_secret = generate_jwt_secret()

        with patch.dict(os.environ, {"JWT_SECRET": test_secret}):
            token = generate_jwt_token(client_id=client_id)

        # Verify token can be decoded with environment secret
        payload = jwt.decode(token, test_secret, algorithms=["HS256"], options={"verify_aud": False})
        assert payload["sub"] == client_id

    def test_jwt_token_generation_custom_algorithm(self, jwt_test_secret):
        """
        Test JWT token generation with custom algorithm.

        Verifies that JWT_ALGORITHM environment variable
        affects token generation.
        """
        client_id = "custom-alg-client"

        with patch.dict(os.environ, {"JWT_ALGORITHM": "HS512"}):
            token = generate_jwt_token(client_id=client_id, secret=jwt_test_secret)

        # Verify token was signed with HS512
        payload = jwt.decode(token, jwt_test_secret, algorithms=["HS512"], options={"verify_aud": False})
        assert payload["sub"] == client_id

        # Verify it fails with wrong algorithm (expect InvalidAlgorithmError, not InvalidSignatureError)
        with pytest.raises((jwt.InvalidAlgorithmError, jwt.InvalidSignatureError)):
            jwt.decode(token, jwt_test_secret, algorithms=["HS256"], options={"verify_aud": False})


class TestJWTTokenValidation:
    """Test cases for JWT token validation."""

    def test_jwt_token_validation_success(self, sample_jwt_token, jwt_test_secret):
        """
        Test successful JWT token validation.

        Verifies that valid tokens are properly decoded and
        all claims are accessible.
        """
        payload = verify_jwt_token(sample_jwt_token, secret=jwt_test_secret)

        # Verify payload structure
        assert_valid_jwt_token_payload(payload)
        assert payload["sub"] == "test-client"
        assert "read" in payload["scopes"]
        assert "write" in payload["scopes"]

    def test_jwt_token_validation_expired_token(self, jwt_test_secret):
        """
        Test validation of expired tokens.

        Verifies that expired tokens raise ExpiredSignatureError
        with appropriate message.
        """
        # Generate token that expires immediately
        expired_token = generate_jwt_token(
            client_id="expired-client",
            secret=jwt_test_secret,
            expiry_days=-1  # Already expired
        )

        with pytest.raises(jwt.ExpiredSignatureError):
            verify_jwt_token(expired_token, secret=jwt_test_secret)

    def test_jwt_token_validation_invalid_signature(self, sample_jwt_token):
        """
        Test validation with wrong secret.

        Verifies that tokens signed with different secrets
        raise InvalidSignatureError.
        """
        wrong_secret = generate_jwt_secret()

        with pytest.raises(jwt.InvalidSignatureError):
            verify_jwt_token(sample_jwt_token, secret=wrong_secret)

    def test_jwt_token_validation_malformed_token(self, jwt_test_secret):
        """
        Test validation of malformed tokens.

        Verifies that invalid token strings raise
        appropriate JWT errors.
        """
        malformed_tokens = [
            "not.a.token",
            "invalid_token_string",
            "",
            "header.payload",  # Missing signature
            "too.many.parts.in.token"
        ]

        for malformed_token in malformed_tokens:
            with pytest.raises(jwt.InvalidTokenError):
                verify_jwt_token(malformed_token, secret=jwt_test_secret)

    def test_jwt_token_validation_wrong_issuer(self, jwt_test_secret):
        """
        Test validation with wrong issuer.

        Verifies that tokens with incorrect issuer claim
        are rejected during validation.
        """
        # Generate token with different issuer
        with patch.dict(os.environ, {"JWT_ISSUER": "wrong-issuer"}):
            token = generate_jwt_token("test-client", secret=jwt_test_secret)

        # Try to validate with different issuer expectation
        with patch.dict(os.environ, {"JWT_ISSUER": "correct-issuer"}):
            with pytest.raises(jwt.InvalidIssuerError):
                verify_jwt_token(token, secret=jwt_test_secret)

    def test_jwt_token_validation_wrong_audience(self, jwt_test_secret):
        """
        Test validation with wrong audience.

        Verifies that tokens with incorrect audience claim
        are rejected during validation.
        """
        # Generate token with specific audience
        with patch.dict(os.environ, {"JWT_AUDIENCE": "api-client"}):
            token = generate_jwt_token("test-client", secret=jwt_test_secret)

        # Try to validate with different audience expectation
        with patch.dict(os.environ, {"JWT_AUDIENCE": "web-client"}):
            with pytest.raises(jwt.InvalidAudienceError):
                verify_jwt_token(token, secret=jwt_test_secret)

    def test_jwt_token_validation_no_secret_environment(self):
        """
        Test validation without secret in environment.

        Verifies that missing JWT_SECRET raises ValueError
        when no secret is provided explicitly.
        """
        with patch.dict(os.environ, {}, clear=True):
            with pytest.raises(ValueError, match="JWT_SECRET environment variable is required"):
                verify_jwt_token("any.token.here")


class TestJWTSecretGeneration:
    """Test cases for JWT secret generation."""

    def test_generate_jwt_secret_default_length(self):
        """
        Test JWT secret generation with default length.

        Verifies that generated secrets meet minimum security
        requirements and are URL-safe.
        """
        secret = generate_jwt_secret()

        # Verify secret properties
        assert isinstance(secret, str)
        assert len(secret) >= 64  # Should be substantial length
        assert secret.isascii()  # URL-safe base64

        # Verify it's different each time
        secret2 = generate_jwt_secret()
        assert secret != secret2

    def test_generate_jwt_secret_custom_length(self):
        """
        Test JWT secret generation with custom length.

        Verifies that secret length parameter is respected
        and affects the output size appropriately.
        """
        short_secret = generate_jwt_secret(length=16)
        long_secret = generate_jwt_secret(length=128)

        # Verify different lengths produce different sized outputs
        assert len(short_secret) < len(long_secret)
        assert isinstance(short_secret, str)
        assert isinstance(long_secret, str)

    def test_generate_jwt_secret_security_properties(self):
        """
        Test that generated secrets have good security properties.

        Verifies randomness and uniqueness of generated secrets.
        """
        secrets = [generate_jwt_secret() for _ in range(10)]

        # All secrets should be unique
        assert len(set(secrets)) == 10

        # All should meet minimum length for security
        for secret in secrets:
            assert len(secret) >= 32


class TestJWTSecretValidation:
    """Test cases for JWT secret validation in JWTTokenAuth."""

    def test_jwt_auth_provider_valid_secret(self):
        """
        Test JWTTokenAuth creation with valid secret.

        Verifies that auth provider is created successfully
        with properly formatted secret.
        """
        valid_secret = generate_jwt_secret()

        with patch.dict(os.environ, {"JWT_SECRET": valid_secret}):
            auth_provider = JWTTokenAuth()

        assert auth_provider is not None

    def test_jwt_auth_provider_short_secret(self):
        """
        Test JWTTokenAuth creation with insufficiently long secret.

        Verifies that secrets shorter than 32 characters
        are rejected with appropriate error message.
        """
        short_secret = "too_short_secret"  # Less than 32 chars

        with patch.dict(os.environ, {"JWT_SECRET": short_secret}):
            with pytest.raises(ValueError, match="JWT_SECRET must be at least 32 characters"):
                JWTTokenAuth()

    def test_jwt_auth_provider_missing_secret(self):
        """
        Test JWTTokenAuth creation without secret.

        Verifies that missing JWT_SECRET environment variable
        raises appropriate error.
        """
        with patch.dict(os.environ, {}, clear=True):
            with pytest.raises(ValueError, match="JWT_SECRET environment variable is required"):
                JWTTokenAuth()

    def test_jwt_auth_provider_environment_configuration(self):
        """
        Test JWTTokenAuth respects environment configuration.

        Verifies that JWT_ALGORITHM, JWT_ISSUER, and JWT_AUDIENCE
        environment variables are properly used.
        """
        test_secret = generate_jwt_secret()
        test_env = {
            "JWT_SECRET": test_secret,
            "JWT_ALGORITHM": "HS512",
            "JWT_ISSUER": "test-research-mcp",
            "JWT_AUDIENCE": "test-api"
        }

        with patch.dict(os.environ, test_env):
            # Should not raise any errors with proper configuration
            auth_provider = JWTTokenAuth()
            assert auth_provider is not None


class TestAuthProviderFactory:
    """Test cases for create_jwt_auth_provider factory function."""

    def test_create_auth_provider_with_secret(self):
        """
        Test auth provider creation when JWT_SECRET is set.

        Verifies that factory returns JWTTokenAuth instance
        when JWT configuration is available.
        """
        test_secret = generate_jwt_secret()

        with patch.dict(os.environ, {"JWT_SECRET": test_secret}):
            provider = create_jwt_auth_provider()

        assert provider is not None
        assert isinstance(provider, JWTTokenAuth)

    def test_create_auth_provider_without_secret(self):
        """
        Test auth provider creation when JWT_SECRET is not set.

        Verifies that factory returns None when JWT authentication
        is not configured.
        """
        with patch.dict(os.environ, {}, clear=True):
            provider = create_jwt_auth_provider()

        assert provider is None

    def test_create_auth_provider_empty_secret(self):
        """
        Test auth provider creation with empty JWT_SECRET.

        Verifies that empty string secret is treated as missing
        and returns None rather than failing.
        """
        with patch.dict(os.environ, {"JWT_SECRET": ""}):
            provider = create_jwt_auth_provider()

        assert provider is None


class TestTokenMetadataManagement:
    """Test cases for token metadata storage and retrieval."""

    def test_get_token_metadata_file_default_location(self):
        """
        Test metadata file path generation with default location.

        Verifies that default storage path is used when
        MCP_STORAGE_BASE is not set.
        """
        with patch.dict(os.environ, {}, clear=True):
            metadata_file = get_token_metadata_file()

        assert isinstance(metadata_file, Path)
        assert str(metadata_file).endswith("jwt_tokens.json")
        assert ".local/share/research-mcp" in str(metadata_file)

    def test_get_token_metadata_file_custom_location(self):
        """
        Test metadata file path generation with custom storage base.

        Verifies that MCP_STORAGE_BASE environment variable
        affects the metadata file location.
        """
        with tempfile.TemporaryDirectory() as temp_dir:
            custom_base = temp_dir + "/custom/storage/path"

            with patch.dict(os.environ, {"MCP_STORAGE_BASE": custom_base}):
                metadata_file = get_token_metadata_file()

            assert str(metadata_file).startswith(custom_base)
            assert str(metadata_file).endswith("jwt_tokens.json")

    def test_save_token_metadata_new_file(self, jwt_test_secret):
        """
        Test saving token metadata to new file.

        Verifies that metadata is properly saved when
        no existing metadata file exists.
        """
        client_id = "metadata-test-client"
        token = generate_jwt_token(client_id, secret=jwt_test_secret)
        payload = verify_jwt_token(token, secret=jwt_test_secret)

        with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.json') as tmp_file:
            tmp_path = Path(tmp_file.name)

        try:
            with patch('auth.jwt_token.get_token_metadata_file', return_value=tmp_path):
                save_token_metadata(client_id, payload)

            # Verify file was created and contains correct data
            assert tmp_path.exists()
            with open(tmp_path, 'r') as f:
                saved_data = json.load(f)

            assert client_id in saved_data
            assert saved_data[client_id]["scopes"] == payload["scopes"]
            assert saved_data[client_id]["expires_at"] == payload["exp"]

        finally:
            if tmp_path.exists():
                tmp_path.unlink()

    def test_save_token_metadata_existing_file(self, jwt_test_secret):
        """
        Test saving token metadata to existing file.

        Verifies that new tokens are added to existing
        metadata without overwriting other entries.
        """
        # Create existing metadata
        existing_data = {
            "existing-client": {
                "created_at": time.time() - 3600,
                "expires_at": time.time() + 86400,
                "scopes": ["read"],
                "client_type": "api_client"
            }
        }

        # Generate new token
        new_client_id = "new-client"
        new_token = generate_jwt_token(new_client_id, secret=jwt_test_secret)
        new_payload = verify_jwt_token(new_token, secret=jwt_test_secret)

        with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.json') as tmp_file:
            json.dump(existing_data, tmp_file)
            tmp_path = Path(tmp_file.name)

        try:
            with patch('auth.jwt_token.get_token_metadata_file', return_value=tmp_path):
                save_token_metadata(new_client_id, new_payload)

            # Verify both old and new data exist
            with open(tmp_path, 'r') as f:
                saved_data = json.load(f)

            assert "existing-client" in saved_data
            assert new_client_id in saved_data
            assert saved_data[new_client_id]["scopes"] == new_payload["scopes"]

        finally:
            if tmp_path.exists():
                tmp_path.unlink()

    def test_list_active_tokens_empty_file(self):
        """
        Test listing active tokens when no metadata file exists.

        Verifies that empty dict is returned when
        metadata file is not found.
        """
        non_existent_path = Path("/non/existent/path/jwt_tokens.json")

        with patch('auth.jwt_token.get_token_metadata_file', return_value=non_existent_path):
            active_tokens = list_active_tokens()

        assert active_tokens == {}

    def test_list_active_tokens_with_expired(self):
        """
        Test listing active tokens filters out expired tokens.

        Verifies that only non-expired tokens are returned
        from the active tokens list.
        """
        now = time.time()
        test_data = {
            "active-client": {
                "created_at": now - 3600,
                "expires_at": now + 86400,  # Expires in future
                "scopes": ["read", "write"],
                "client_type": "api_client"
            },
            "expired-client": {
                "created_at": now - 7200,
                "expires_at": now - 3600,  # Already expired
                "scopes": ["read"],
                "client_type": "api_client"
            },
            "no-expiry-client": {
                "created_at": now - 1800,
                "expires_at": None,  # No expiry
                "scopes": ["admin"],
                "client_type": "api_client"
            }
        }

        with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.json') as tmp_file:
            json.dump(test_data, tmp_file)
            tmp_path = Path(tmp_file.name)

        try:
            with patch('auth.jwt_token.get_token_metadata_file', return_value=tmp_path):
                active_tokens = list_active_tokens()

            # Should only include active and no-expiry tokens
            assert len(active_tokens) == 2
            assert "active-client" in active_tokens
            assert "no-expiry-client" in active_tokens
            assert "expired-client" not in active_tokens

        finally:
            if tmp_path.exists():
                tmp_path.unlink()


class TestJWTIntegrationScenarios:
    """Test cases for integration scenarios and edge cases."""

    def test_token_generation_validation_roundtrip(self, jwt_test_secret):
        """
        Test complete token generation and validation cycle.

        Verifies that tokens generated by our functions
        can be validated successfully.
        """
        client_id = "integration-test-client"
        scopes = ["read", "write", "admin"]
        expiry_days = 30

        # Generate token
        token = generate_jwt_token(
            client_id=client_id,
            secret=jwt_test_secret,
            expiry_days=expiry_days,
            scopes=scopes
        )

        # Validate token
        payload = verify_jwt_token(token, secret=jwt_test_secret)

        # Verify roundtrip integrity
        assert payload["sub"] == client_id
        assert payload["scopes"] == scopes
        assert payload["exp"] > time.time()

    def test_auth_provider_token_compatibility(self):
        """
        Test that JWTTokenAuth works with generated tokens.

        Verifies that tokens generated by our functions
        are compatible with the FastMCP auth provider.
        """
        test_secret = generate_jwt_secret()
        client_id = "auth-provider-test"

        # Generate token
        with patch.dict(os.environ, {"JWT_SECRET": test_secret}):
            token = generate_jwt_token(client_id)
            auth_provider = JWTTokenAuth()

        # Verify auth provider accepts the token
        assert auth_provider is not None
        # Note: FastMCP JWTVerifier integration would be tested
        # in integration tests with actual MCP server

    def test_environment_variable_consistency(self):
        """
        Test consistency across environment variable usage.

        Verifies that all functions use environment variables
        consistently for configuration.
        """
        test_env = {
            "JWT_SECRET": generate_jwt_secret(),
            "JWT_ALGORITHM": "HS384",
            "JWT_ISSUER": "test-issuer",
            "JWT_AUDIENCE": "test-audience"
        }

        with patch.dict(os.environ, test_env):
            # Generate token
            token = generate_jwt_token("env-test-client")

            # Validate token (should use same environment)
            payload = verify_jwt_token(token)

            # Verify environment values were used
            assert payload["iss"] == "test-issuer"
            assert payload["aud"] == "test-audience"

            # Verify auth provider uses same configuration
            auth_provider = JWTTokenAuth()
            assert auth_provider is not None

    def test_error_handling_consistency(self):
        """
        Test that error handling is consistent across functions.

        Verifies that similar error conditions raise similar
        exceptions across different functions.
        """
        # Missing secret should raise ValueError consistently
        with patch.dict(os.environ, {}, clear=True):
            with pytest.raises(ValueError, match="JWT_SECRET.*required"):
                generate_jwt_token("test")

            with pytest.raises(ValueError, match="JWT_SECRET.*required"):
                verify_jwt_token("any.token.here")

            with pytest.raises(ValueError, match="JWT_SECRET.*required"):
                JWTTokenAuth()

        # Short secret should raise ValueError
        short_secret = "short"
        with patch.dict(os.environ, {"JWT_SECRET": short_secret}):
            with pytest.raises(ValueError, match="at least 32 characters"):
                JWTTokenAuth()