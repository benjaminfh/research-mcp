"""
Pytest configuration and shared test fixtures for the research-mcp-bugfix test suite.

Provides test database setup, mock services, and common utilities
for unit and integration testing.
"""

import asyncio
import json
import pytest
import tempfile
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional
from unittest.mock import AsyncMock, Mock, patch

import pytest_asyncio
from sqlmodel import SQLModel, create_engine, Session, select
from aioresponses import aioresponses

# Import the models we need to test
from core.models.paper import Paper, Author, ProcessedVersion
from core.models.enums import PaperStatus, PaperSource
from tools.base.dto import PaperMetadata, SearchResult, PaperAvailability
from auth.jwt_token import generate_jwt_token, generate_jwt_secret


# Set pytest-asyncio mode
pytestmark = pytest.mark.asyncio


@pytest.fixture(scope="session")
def event_loop():
    """Create an instance of the default event loop for the test session."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture
def temp_db_path():
    """Create a temporary database path for testing."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    yield db_path
    # Cleanup
    if os.path.exists(db_path):
        os.unlink(db_path)


@pytest.fixture
def test_engine(temp_db_path):
    """Create a test database engine with in-memory SQLite."""
    engine = create_engine(f"sqlite:///{temp_db_path}", echo=False)
    SQLModel.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def test_session(test_engine):
    """Create a test database session."""
    with Session(test_engine) as session:
        yield session
        session.rollback()


# Test data factories
@pytest.fixture
def sample_paper_metadata():
    """Create sample paper metadata for testing."""
    return PaperMetadata(
        identifier="10.1000/test.doi.123",
        title="Test Paper: Machine Learning Advances",
        authors=["Jane Doe", "John Smith"],
        abstract="This is a test abstract about machine learning advances.",
        year=2023,
        pdf_url="https://arxiv.org/pdf/2301.00001.pdf",
        doi="10.1000/test.doi.123",
        arxiv_id="2301.00001",
        openalex_id="https://openalex.org/W123456789",
        citation_count=42,
        source=PaperSource.OPENALEX
    )


@pytest.fixture
def sample_paper_entity(sample_paper_metadata):
    """Create a sample Paper entity for testing."""
    return Paper(
        identifier=sample_paper_metadata.identifier,
        doi=sample_paper_metadata.doi,
        arxiv_id=sample_paper_metadata.arxiv_id,
        openalex_id=sample_paper_metadata.openalex_id,
        title=sample_paper_metadata.title,
        abstract=sample_paper_metadata.abstract,
        authors=[Author(name=name) for name in sample_paper_metadata.authors],
        year=sample_paper_metadata.year,
        citations_count=sample_paper_metadata.citation_count or 0,
        source=sample_paper_metadata.source,
        status=PaperStatus.COMPLETED,
        processed_content=[
            ProcessedVersion(
                processor_name="fast",
                content="# Test Paper: Machine Learning Advances\n\nThis is processed content from fast processor.",
                timestamp=datetime.now(timezone.utc)
            )
        ]
    )


@pytest.fixture
def multiple_paper_metadata():
    """Create multiple paper metadata entries for testing."""
    return [
        PaperMetadata(
            identifier="10.1000/test.1",
            title="First Test Paper",
            authors=["Author One"],
            abstract="First test abstract",
            year=2023,
            source=PaperSource.OPENALEX
        ),
        PaperMetadata(
            identifier="10.1000/test.2",
            title="Second Test Paper",
            authors=["Author Two"],
            abstract="Second test abstract",
            year=2023,
            source=PaperSource.ARXIV
        ),
        PaperMetadata(
            identifier="10.1000/test.3",
            title="Third Test Paper",
            authors=["Author Three"],
            abstract="Third test abstract",
            year=2023,
            source=PaperSource.UNPAYWALL
        )
    ]


@pytest.fixture
def sample_search_result(multiple_paper_metadata):
    """Create a sample search result for testing."""
    return SearchResult(
        papers=multiple_paper_metadata,
        total_count=3,
        source=PaperSource.OPENALEX,
        query="machine learning"
    )


@pytest.fixture
def sample_availability_results(multiple_paper_metadata):
    """Create sample availability results for testing."""
    return [
        PaperAvailability(
            identifier=paper.identifier,
            available=True,
            sources=[paper.source] if paper.source else []
        )
        for paper in multiple_paper_metadata
    ]


# Mock services
@pytest.fixture
def mock_openalex_responses():
    """Mock OpenAlex API responses."""
    return {
        "search_success": {
            "results": [
                {
                    "id": "https://openalex.org/W123456789",
                    "title": "Test Paper: Machine Learning Advances",
                    "doi": "https://doi.org/10.1000/test.doi.123",
                    "publication_year": 2023,
                    "authorships": [
                        {"author": {"display_name": "Jane Doe"}},
                        {"author": {"display_name": "John Smith"}}
                    ],
                    "abstract_inverted_index": {"test": [0], "abstract": [1]},
                    "cited_by_count": 42
                }
            ],
            "meta": {"count": 1}
        },
        "search_empty": {
            "results": [],
            "meta": {"count": 0}
        }
    }


@pytest.fixture
def mock_aioresponses():
    """Create aioresponses mock for HTTP requests."""
    with aioresponses() as m:
        yield m


@pytest.fixture
def mock_environment_variables():
    """Mock environment variables for testing."""
    mock_env = {
        "SEARCH_RESULTS": "40",
        "SEARCH_RESULTS_MULTIPLIER": "2",
        "PREFETCH_TOP_N": "5",
        "JWT_SECRET": generate_jwt_secret(),
        "JWT_ALGORITHM": "HS256",
        "JWT_ISSUER": "test-research-mcp",
        "JWT_AUDIENCE": "test-mcp-api"
    }

    with patch.dict(os.environ, mock_env):
        yield mock_env


@pytest.fixture
def jwt_test_secret():
    """Generate a test JWT secret."""
    return generate_jwt_secret()


@pytest.fixture
def sample_jwt_token(jwt_test_secret):
    """Create a sample JWT token for testing."""
    return generate_jwt_token(
        client_id="test-client",
        secret=jwt_test_secret,
        expiry_days=90,
        scopes=["read", "write"]
    )


# Async test helpers
class AsyncMockHelper:
    """Helper class for creating async mocks."""

    @staticmethod
    def create_mock_search_response(papers: List[PaperMetadata]) -> SearchResult:
        """Create a mock search response."""
        return SearchResult(
            papers=papers,
            total_count=len(papers),
            source=PaperSource.OPENALEX,
            query="test query"
        )

    @staticmethod
    def create_mock_availability_response(available: bool = True) -> PaperAvailability:
        """Create a mock availability response."""
        return PaperAvailability(
            identifier="test-id",
            available=available,
            sources=[PaperSource.OPENALEX] if available else []
        )


@pytest.fixture
def async_mock_helper():
    """Provide async mock helper utilities."""
    return AsyncMockHelper


# Test assertion helpers
def decode_tool_result(raw: str) -> Dict[str, Any]:
    """
    Decode the JSON string returned by an MCP tool into a dict.

    search() and fetch() return serialised JSON (model_dump_json), not dicts -
    see the research_server module docstring. The assertion helpers below
    validate the decoded structure, so tool results must be passed through
    here first.
    """
    assert isinstance(raw, str), (
        f"MCP tools must return a JSON string, got {type(raw).__name__}"
    )
    return json.loads(raw)


def assert_valid_search_result(result: Dict[str, Any]):
    """Validate search result structure matches OpenAI Research Tools spec."""
    assert "results" in result
    assert isinstance(result["results"], list)

    for paper in result["results"]:
        assert "id" in paper
        assert "title" in paper
        assert "url" in paper
        assert paper["id"] is not None
        assert paper["title"] is not None


def assert_valid_fetch_result(result: Dict[str, Any]):
    """Validate fetch result structure matches OpenAI Research Tools spec."""
    required_fields = ["id", "title", "text", "url"]

    for field in required_fields:
        assert field in result, f"Required field '{field}' missing from fetch result"

    # Optional metadata field validation
    if "metadata" in result:
        metadata = result["metadata"]
        assert isinstance(metadata, dict)


def assert_valid_paper_entity(paper: Paper):
    """Validate Paper entity integrity."""
    assert paper.identifier is not None
    assert paper.created_at <= paper.updated_at
    assert isinstance(paper.status, PaperStatus)

    if paper.year is not None:
        current_year = datetime.now().year
        assert 1900 <= paper.year <= current_year + 1

    if paper.pdf_path is not None:
        assert Path(paper.pdf_path).is_absolute()


def assert_valid_jwt_token_payload(payload: Dict[str, Any]):
    """Validate JWT token payload structure."""
    required_claims = ["sub", "iss", "aud", "iat", "exp"]

    for claim in required_claims:
        assert claim in payload, f"Required JWT claim '{claim}' missing"

    # Verify expiration is in the future
    current_time = datetime.now().timestamp()
    assert payload["exp"] > current_time, "JWT token is expired"


# Mock file system operations
@pytest.fixture
def mock_file_system():
    """Mock file system operations for PDF handling."""
    mock_fs = {}

    def mock_write_file(path: str, content: str):
        mock_fs[path] = content

    def mock_read_file(path: str):
        return mock_fs.get(path, "")

    def mock_file_exists(path: str):
        return path in mock_fs

    return {
        "write_file": mock_write_file,
        "read_file": mock_read_file,
        "file_exists": mock_file_exists,
        "files": mock_fs
    }


# Cleanup utilities
@pytest.fixture(autouse=True)
def cleanup_test_environment():
    """Automatically clean up test environment after each test."""
    yield
    # Cleanup any test artifacts, temporary files, etc.
    # This runs after each test automatically


# Export assertion helpers for use in tests
__all__ = [
    "assert_valid_search_result",
    "assert_valid_fetch_result",
    "assert_valid_paper_entity",
    "assert_valid_jwt_token_payload"
]