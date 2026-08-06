"""
Unit tests for research_server.py MCP endpoints.

Tests the main MCP server functionality including search and fetch endpoints,
metadata building, and configuration management according to the OpenAI
Research Tools specification.
"""

import os
import pytest
from unittest.mock import AsyncMock, Mock, patch, MagicMock
from datetime import datetime, timezone
from fastmcp.exceptions import ToolError

# Import the modules under test
import research_server
from research_server import (
    _build_fetch_metadata,
    _build_paper_url,
    SEARCH_RESULTS,
    SEARCH_RESULTS_MULTIPLIER,
    PREFETCH_TOP_N
)

# Access the underlying functions from FastMCP FunctionTool objects
search = research_server.search.fn
fetch = research_server.fetch.fn
from core.models.paper import Paper, Author, ProcessedVersion
from core.models.enums import PaperStatus, PaperSource
from tools.base.dto import PaperMetadata, SearchResult

# Import test utilities
from conftest import (
    decode_tool_result,
    assert_valid_search_result,
    assert_valid_fetch_result
)


class TestSearchEndpoint:
    """Test cases for the search MCP endpoint."""

    @pytest.mark.asyncio
    async def test_search_endpoint_success(
        self,
        sample_search_result,
        mock_environment_variables
    ):
        """
        Test search endpoint returns properly formatted results.

        Verifies that search endpoint calls search_available_papers correctly
        and returns results in the correct format for OpenAI Research Tools.
        """
        query = "machine learning transformers"

        # Mock the search_available_papers function
        with patch('research_server.search_available_papers') as mock_search:
            mock_search.return_value = sample_search_result

            # Call the search endpoint
            result = decode_tool_result(await search(query))

            # Verify the upstream function was called correctly
            mock_search.assert_called_once_with(
                query=query,
                limit=SEARCH_RESULTS,  # SEARCH_RESULTS from environment
                search_multiplier=SEARCH_RESULTS_MULTIPLIER,  # SEARCH_RESULTS_MULTIPLIER
                prefetch_count=PREFETCH_TOP_N  # PREFETCH_TOP_N
            )

            # Verify result structure
            assert_valid_search_result(result)
            assert len(result["results"]) == 3

            # Verify each paper has required fields
            for paper in result["results"]:
                assert "id" in paper
                assert "title" in paper
                assert "url" in paper
                assert paper["id"] is not None
                assert paper["title"] is not None

    @pytest.mark.asyncio
    async def test_search_endpoint_empty_results(self, mock_environment_variables):
        """
        Test search endpoint handles empty results gracefully.

        Verifies that when search_available_papers returns no results,
        the endpoint still returns a valid response structure.
        """
        query = "nonexistent query with no results"
        empty_result = SearchResult.empty_search_result(
            source=PaperSource.OPENALEX,
            query=query
        )

        with patch('research_server.search_available_papers') as mock_search:
            mock_search.return_value = empty_result

            result = decode_tool_result(await search(query))

            # Verify result structure is maintained
            assert_valid_search_result(result)
            assert len(result["results"]) == 0
            assert result["results"] == []

    @pytest.mark.skip(reason="Module reloading causes test to hang - needs investigation")
    @pytest.mark.asyncio
    async def test_search_endpoint_configuration(self, mock_environment_variables):
        """
        Test search endpoint uses correct configuration values.

        Verifies that environment variables are properly used for
        search parameters.
        """
        # TODO: Fix module reloading issue that causes this test to hang
        pass

    @pytest.mark.asyncio
    async def test_search_endpoint_error_handling(self, mock_environment_variables):
        """
        Test search endpoint handles upstream errors gracefully.

        Verifies that exceptions from search_available_papers are
        properly handled without crashing the endpoint.
        """
        query = "error inducing query"

        with patch('research_server.search_available_papers') as mock_search:
            mock_search.side_effect = Exception("Search service error")

            # The endpoint should propagate the exception
            with pytest.raises(Exception, match="Search service error"):
                await search(query)


class TestFetchEndpoint:
    """Test cases for the fetch MCP endpoint."""

    @pytest.mark.asyncio
    async def test_fetch_endpoint_processed_pdf(self, sample_paper_entity):
        """
        Test fetch endpoint returns processed PDF content.

        Verifies that fetch returns processed content when a paper
        has completed processing with versioned content available.
        """
        paper_id = sample_paper_entity.identifier

        with patch('research_server.fetch_paper_by_identifier_async') as mock_fetch:
            mock_fetch.return_value = sample_paper_entity

            result = decode_tool_result(await fetch(paper_id))

            # Verify the upstream function was called correctly
            mock_fetch.assert_called_once_with(
                paper_id,
                wait_for_processing=True,
                max_wait_seconds=30
            )

            # Verify result structure
            assert_valid_fetch_result(result)
            assert result["id"] == paper_id
            assert result["title"] == sample_paper_entity.title

    @pytest.mark.asyncio
    async def test_fetch_endpoint_processing_status(self):
        """
        Test fetch endpoint handles papers still in processing state.

        Verifies that papers with QUEUED or PROCESSING status return
        appropriate status information and guidance.
        """
        paper_id = "10.1000/processing.paper"
        processing_paper = Paper(
            identifier=paper_id,
            title="Processing Paper",
            status=PaperStatus.PROCESSING,
            doi="10.1000/processing.paper",
            abstract="This paper is currently being processed."
        )

        with patch('research_server.fetch_paper_by_identifier_async') as mock_fetch:
            mock_fetch.return_value = processing_paper

            result = decode_tool_result(await fetch(paper_id))

            # Verify result structure
            assert_valid_fetch_result(result)
            assert result["id"] == paper_id
            assert result["title"] == "Processing Paper"

    @pytest.mark.asyncio
    async def test_fetch_endpoint_abstract_only(self):
        """
        Test fetch endpoint handles papers with abstract but no PDF.

        Verifies that papers without processed content but with abstracts
        return the abstract content with appropriate source metadata.
        """
        paper_id = "10.1000/abstract.only"
        abstract_paper = Paper(
            identifier=paper_id,
            title="Abstract Only Paper",
            abstract="This is an abstract-only paper for testing.",
            status=PaperStatus.METADATA_AVAILABLE,
            doi="10.1000/abstract.only"
        )

        with patch('research_server.fetch_paper_by_identifier_async') as mock_fetch:
            mock_fetch.return_value = abstract_paper

            result = decode_tool_result(await fetch(paper_id))

            # Verify result structure
            assert_valid_fetch_result(result)
            assert result["id"] == paper_id
            assert "Abstract:" in result["text"]
            assert "(Full text not available.)" in result["text"]

    @pytest.mark.asyncio
    async def test_fetch_endpoint_error_case(self):
        """
        Test fetch endpoint handles papers that cannot be retrieved.

        Verifies that papers without any content return appropriate
        error messages and metadata.
        """
        paper_id = "10.1000/unavailable.paper"
        unavailable_paper = Paper(
            identifier=paper_id,
            title=None,
            abstract=None,
            status=PaperStatus.DOI_NOT_FOUND
        )

        with patch('research_server.fetch_paper_by_identifier_async') as mock_fetch:
            mock_fetch.return_value = unavailable_paper

            result = decode_tool_result(await fetch(paper_id))

            # Verify result structure
            assert_valid_fetch_result(result)
            assert result["id"] == paper_id
            assert "Unable to fetch content" in result["text"]

    @pytest.mark.asyncio
    async def test_fetch_endpoint_url_generation(self):
        """
        Test fetch endpoint generates correct DOI URLs.

        Verifies that DOI URLs are properly cleaned and formatted
        in the response.
        """
        paper_id = "10.1000/test.doi"
        paper_with_doi = Paper(
            identifier=paper_id,
            title="Paper with DOI",
            doi="https://doi.org/10.1000/test.doi",  # With prefix
            abstract="Test abstract",
            status=PaperStatus.METADATA_AVAILABLE
        )

        with patch('research_server.fetch_paper_by_identifier_async') as mock_fetch:
            mock_fetch.return_value = paper_with_doi

            result = decode_tool_result(await fetch(paper_id))

            # The prefixed DOI is normalised on the entity, so the URL carries
            # exactly one https://doi.org/ prefix rather than a doubled one
            assert result["url"] == "https://doi.org/10.1000/test.doi"


class TestBuildPaperUrl:
    """Test cases for _build_paper_url identifier coalescing."""

    def test_doi_is_preferred_over_openalex_id(self):
        paper = Paper(
            identifier="x",
            doi="10.1000/test.doi",
            openalex_id="https://openalex.org/W1"
        )
        assert _build_paper_url(paper) == "https://doi.org/10.1000/test.doi"

    def test_openalex_id_is_used_when_there_is_no_doi(self):
        paper = Paper(identifier="x", openalex_id="https://openalex.org/W1")
        assert _build_paper_url(paper) == "https://openalex.org/W1"

    def test_empty_string_when_no_identifier_yields_a_url(self):
        assert _build_paper_url(Paper(identifier="x")) == ""

    def test_same_rule_applies_to_search_metadata(self):
        """search() passes PaperMetadata and fetch() passes Paper - one rule for both."""
        metadata = PaperMetadata(identifier="x", doi="10.1000/test.doi")
        assert _build_paper_url(metadata) == "https://doi.org/10.1000/test.doi"

    def test_url_form_doi_does_not_produce_a_doubled_prefix(self):
        """The doi validator normalises first, so the prefix is applied once."""
        paper = Paper(identifier="x", doi="https://doi.org/10.1000/test.doi")
        assert _build_paper_url(paper) == "https://doi.org/10.1000/test.doi"


class TestBuildFetchMetadata:
    """Test cases for _build_fetch_metadata helper function."""

    def test_build_metadata_completed_paper(self, sample_paper_entity):
        """
        Test metadata building for completed papers.

        Verifies that metadata correctly reflects paper status,
        processing state, and content availability.
        """
        metadata = _build_fetch_metadata(sample_paper_entity)

        # Verify status information
        assert metadata["status"] == PaperStatus.COMPLETED.value
        assert metadata["processing_status"] == PaperStatus.COMPLETED.value
        assert metadata["has_markdown"] is True

    def test_build_metadata_processing_paper(self):
        """
        Test metadata building for papers in processing state.

        Verifies that processing status explanations are provided
        for papers still being processed.
        """
        processing_paper = Paper(
            identifier="test-processing",
            title="Processing Paper",
            status=PaperStatus.PROCESSING
        )

        metadata = _build_fetch_metadata(processing_paper)

        # Verify processing status explanation
        assert metadata["status"] == PaperStatus.PROCESSING.value
        assert "status_explanation" in metadata
        assert "15-60 seconds" in metadata["status_explanation"]

    def test_build_metadata_queued_paper(self):
        """
        Test metadata building for queued papers.

        Verifies that queued papers get appropriate status explanations
        and guidance for users.
        """
        queued_paper = Paper(
            identifier="test-queued",
            title="Queued Paper",
            status=PaperStatus.QUEUED
        )

        metadata = _build_fetch_metadata(queued_paper)

        # Verify queued status handling
        assert metadata["status"] == PaperStatus.QUEUED.value
        assert "status_explanation" in metadata
        assert "try fetching again shortly" in metadata["status_explanation"]

    def test_build_metadata_pdf_availability(self):
        """
        Test metadata building for PDF availability flags.

        Verifies that PDF availability is correctly indicated
        in the metadata.
        """
        paper_with_pdf = Paper(
            identifier="test-pdf",
            title="Paper with PDF",
            pdf_path="/test/path/paper.pdf",
            status=PaperStatus.PDF_DOWNLOADED
        )

        metadata = _build_fetch_metadata(paper_with_pdf)

        # Verify PDF availability flag
        assert metadata["pdf_available"] is True

    def test_build_metadata_no_pdf(self):
        """
        Test metadata building for papers without PDFs.

        Verifies that papers without PDF paths don't include
        PDF availability flags.
        """
        paper_no_pdf = Paper(
            identifier="test-no-pdf",
            title="Paper without PDF",
            status=PaperStatus.METADATA_AVAILABLE
        )

        metadata = _build_fetch_metadata(paper_no_pdf)

        # Verify no PDF availability flag when no PDF
        assert "pdf_available" not in metadata


class TestConfigurationManagement:
    """Test cases for configuration and environment variable handling."""

    def test_default_configuration_values(self):
        """
        Test that default configuration values are properly set.

        Verifies that when environment variables are not set,
        appropriate defaults are used.
        """
        # Clear environment variables for this test
        env_vars_to_clear = [
            "SEARCH_RESULTS",
            "SEARCH_RESULTS_MULTIPLIER",
            "PREFETCH_TOP_N"
        ]

        with patch.dict(os.environ, {}, clear=False):
            # Remove the specific variables we want to test defaults for
            for var in env_vars_to_clear:
                os.environ.pop(var, None)

            # Reload module to pick up defaults
            import importlib
            importlib.reload(research_server)

            # Verify defaults are set correctly
            assert research_server.SEARCH_RESULTS == 40
            assert research_server.SEARCH_RESULTS_MULTIPLIER == 2
            assert research_server.PREFETCH_TOP_N == 5

    def test_custom_configuration_values(self):
        """
        Test that custom environment configuration is properly loaded.

        Verifies that when environment variables are set, they
        override the defaults correctly.
        """
        custom_config = {
            "SEARCH_RESULTS": "100",
            "SEARCH_RESULTS_MULTIPLIER": "4",
            "PREFETCH_TOP_N": "15"
        }

        with patch.dict(os.environ, custom_config):
            # Reload module to pick up new configuration
            import importlib
            importlib.reload(research_server)

            # Verify custom values are used
            assert research_server.SEARCH_RESULTS == 100
            assert research_server.SEARCH_RESULTS_MULTIPLIER == 4
            assert research_server.PREFETCH_TOP_N == 15


class TestErrorHandling:
    """Test cases for error handling and edge cases."""

    @pytest.mark.parametrize("empty_query", ["", "   ", "\t\n", None])
    @pytest.mark.asyncio
    async def test_search_rejects_empty_queries(self, empty_query, mock_environment_variables):
        """
        Empty and whitespace-only queries are rejected before any work happens.

        Searching on nothing costs an 80-result OpenAlex call, an availability
        check per paper across every repository, and background PDF download
        plus Docling processing of the top 5. It would also report "no papers
        matched", which is a different answer to "your query was empty".
        """
        with patch('research_server.search_available_papers') as mock_search:
            with pytest.raises(ToolError, match="non-empty query"):
                await search(empty_query)

            # Rejection has to happen before the upstream search is reached
            mock_search.assert_not_called()

    @pytest.mark.asyncio
    async def test_search_accepts_query_padded_with_whitespace(
        self,
        sample_search_result,
        mock_environment_variables
    ):
        """A query that is non-empty once stripped is a valid search."""
        with patch('research_server.search_available_papers') as mock_search:
            mock_search.return_value = sample_search_result

            result = decode_tool_result(await search("  machine learning  "))

            assert_valid_search_result(result)
            mock_search.assert_called_once()

    @pytest.mark.parametrize("empty_identifier", ["", "   ", "\t\n", None])
    @pytest.mark.asyncio
    async def test_fetch_rejects_empty_identifiers(self, empty_identifier):
        """
        An absent identifier is a caller bug, not a paper that cannot be found.

        Rejecting says exactly that, rather than reporting "Unable to fetch
        content" and leaving the caller to guess which of the two happened.
        """
        with patch('research_server.fetch_paper_by_identifier_async') as mock_fetch:
            with pytest.raises(ToolError, match="requires a paper identifier"):
                await fetch(empty_identifier)

            # Rejection has to happen before the upstream lookup is reached
            mock_fetch.assert_not_called()

    @pytest.mark.asyncio
    async def test_fetch_reports_unresolvable_identifier_as_content(self):
        """
        A non-empty identifier that resolves to nothing is a real lookup that
        failed, so it returns a normal result explaining that - not an error.
        """
        with patch('research_server.fetch_paper_by_identifier_async') as mock_fetch:
            mock_fetch.return_value = Paper(
                identifier="invalid-doi",
                status=PaperStatus.DOI_NOT_FOUND
            )

            result = decode_tool_result(await fetch("invalid-doi"))

            assert_valid_fetch_result(result)
            assert result["id"] == "invalid-doi"
            assert "Unable to fetch content" in result["text"]


class TestIntegrationScenarios:
    """Test cases for integration scenarios between search and fetch."""

    @pytest.mark.asyncio
    async def test_search_to_fetch_workflow(
        self,
        sample_search_result,
        sample_paper_entity,
        mock_environment_variables
    ):
        """
        Test the complete workflow from search to fetch.

        Verifies that identifiers returned by search can be
        successfully used with the fetch endpoint.
        """
        query = "machine learning"

        # Step 1: Search for papers
        with patch('research_server.search_available_papers') as mock_search:
            mock_search.return_value = sample_search_result
            search_result = decode_tool_result(await search(query))

            # Verify we got results
            assert len(search_result["results"]) > 0
            paper_id = search_result["results"][0]["id"]

        # Step 2: Fetch the first paper
        with patch('research_server.fetch_paper_by_identifier_async') as mock_fetch:
            # Create a paper entity with the correct identifier from search results
            matching_paper = Paper(
                identifier=paper_id,
                title="Test Paper from Search",
                abstract="This is a test paper that matches the search result identifier",
                status=PaperStatus.COMPLETED
            )
            mock_fetch.return_value = matching_paper
            fetch_result = decode_tool_result(await fetch(paper_id))

            # Verify fetch worked with search result
            assert fetch_result["id"] == paper_id
            assert_valid_fetch_result(fetch_result)

    @pytest.mark.asyncio
    async def test_prefetch_coordination(
        self,
        sample_search_result,
        mock_environment_variables
    ):
        """
        Test that prefetch coordination works correctly.

        Verifies that when search is called with prefetch enabled,
        the appropriate prefetch tasks are triggered.
        """
        query = "test prefetch query"

        # Reload module to ensure we use the mock environment values
        import importlib
        importlib.reload(research_server)

        # Get the current values from the reloaded module
        current_search_results = research_server.SEARCH_RESULTS
        current_multiplier = research_server.SEARCH_RESULTS_MULTIPLIER
        current_prefetch = research_server.PREFETCH_TOP_N

        with patch('research_server.search_available_papers') as mock_search:
            mock_search.return_value = sample_search_result

            result = decode_tool_result(await search(query))

            # Verify prefetch parameters were passed correctly using actual environment values
            mock_search.assert_called_once_with(
                query=query,
                limit=current_search_results,
                search_multiplier=current_multiplier,
                prefetch_count=current_prefetch  # Should trigger prefetch
            )

            # Verify search completed successfully
            assert_valid_search_result(result)