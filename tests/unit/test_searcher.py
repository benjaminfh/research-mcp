"""
Unit tests for tools/searcher.py search orchestration.

Tests the search orchestration flow including OpenAlex search,
availability checking, filtering, and prefetch coordination.
"""

import pytest
from unittest.mock import AsyncMock, Mock, patch
from typing import List

from tools.searcher import search_available_papers, _filter_available_papers
from tools.base.dto import PaperMetadata, SearchResult, PaperAvailability
from core.models.enums import PaperSource

# Import test utilities
from conftest import assert_valid_search_result


class TestSearchAvailablePapers:
    """Test cases for the main search orchestration function."""

    @pytest.mark.asyncio
    async def test_search_available_papers_success(
        self,
        multiple_paper_metadata,
        sample_availability_results
    ):
        """
        Test complete search orchestration flow.

        Verifies that search correctly coordinates OpenAlex search,
        availability checking, filtering, and result limiting.
        """
        query = "machine learning transformers"
        limit = 10
        search_multiplier = 2
        prefetch_count = 5

        # Mock OpenAlex search results
        mock_search_result = SearchResult(
            papers=multiple_paper_metadata,
            total_count=len(multiple_paper_metadata),
            source=PaperSource.OPENALEX,
            query=query
        )

        # Mock the dependencies
        with patch('tools.searcher.OpenAlexRepository') as mock_repo_class, \
             patch('tools.searcher.batch_check_availability_async') as mock_availability, \
             patch('tools.searcher.prefetch_papers_background') as mock_prefetch:

            # Setup mocks
            mock_repo = AsyncMock()
            mock_repo_class.return_value = mock_repo
            mock_repo.search_async.return_value = mock_search_result
            mock_availability.return_value = sample_availability_results
            mock_prefetch.return_value = None

            # Call the function
            result = await search_available_papers(
                query=query,
                limit=limit,
                search_multiplier=search_multiplier,
                prefetch_count=prefetch_count
            )

            # Verify OpenAlex search was called with correct multiplier
            mock_repo.search_async.assert_called_once_with(
                query, limit=limit * search_multiplier
            )

            # Verify availability check was called
            mock_availability.assert_called_once()
            availability_call_args = mock_availability.call_args[0][0]
            assert len(availability_call_args) == 3  # All valid papers

            # Verify prefetch was triggered
            mock_prefetch.assert_called_once()
            prefetch_call_args = mock_prefetch.call_args[0]
            assert len(prefetch_call_args[0]) <= limit  # Papers to prefetch
            assert prefetch_call_args[1] == prefetch_count  # Count

            # Verify result structure and content
            assert isinstance(result, SearchResult)
            assert result.source == PaperSource.OPENALEX
            assert result.query == query
            assert len(result.papers) <= limit
            assert result.total_count >= len(result.papers)

    @pytest.mark.asyncio
    async def test_search_no_results(self):
        """
        Test handling of empty search results from OpenAlex.

        Verifies that empty results are handled gracefully without
        triggering availability checks or prefetching.
        """
        query = "nonexistent query with no results"
        empty_search_result = SearchResult.empty_search_result(
            source=PaperSource.OPENALEX,
            query=query
        )

        with patch('tools.searcher.OpenAlexRepository') as mock_repo_class, \
             patch('tools.searcher.batch_check_availability_async') as mock_availability, \
             patch('tools.searcher.prefetch_papers_background') as mock_prefetch:

            # Setup mock for empty results
            mock_repo = AsyncMock()
            mock_repo_class.return_value = mock_repo
            mock_repo.search_async.return_value = empty_search_result

            result = await search_available_papers(query, limit=10)

            # Verify empty result is returned
            assert isinstance(result, SearchResult)
            assert len(result.papers) == 0
            assert result.source == PaperSource.OPENALEX
            assert result.query == query

            # Verify downstream functions not called for empty results
            mock_availability.assert_not_called()
            mock_prefetch.assert_not_called()

    @pytest.mark.asyncio
    async def test_search_with_parameter_validation(self, multiple_paper_metadata, sample_availability_results):
        """
        Test search with various parameter combinations.

        Verifies that the search function correctly handles different
        parameter values and maintains proper coordination.
        """
        query = "test query for parameter validation"

        mock_search_result = SearchResult(
            papers=multiple_paper_metadata,
            total_count=len(multiple_paper_metadata),
            source=PaperSource.OPENALEX,
            query=query
        )

        with patch('tools.searcher.OpenAlexRepository') as mock_repo_class, \
             patch('tools.searcher.batch_check_availability_async') as mock_availability, \
             patch('tools.searcher.prefetch_papers_background') as mock_prefetch:

            mock_repo = AsyncMock()
            mock_repo_class.return_value = mock_repo
            mock_repo.search_async.return_value = mock_search_result
            mock_availability.return_value = sample_availability_results

            # Test with different parameter combinations
            result = await search_available_papers(
                query=query,
                limit=5,
                search_multiplier=3,
                prefetch_count=2
            )

            # Verify search was called with correct parameters
            mock_repo.search_async.assert_called_once_with(query, limit=15)  # 5 * 3

            # Verify result structure
            assert isinstance(result, SearchResult)
            assert len(result.papers) <= 5

    @pytest.mark.asyncio
    async def test_search_with_availability_filtering(self, multiple_paper_metadata):
        """
        Test search behavior when availability filtering removes all papers.

        Verifies that the search handles cases where availability checking
        indicates no papers are actually available.
        """
        query = "query with unavailable papers"

        mock_search_result = SearchResult(
            papers=multiple_paper_metadata,
            total_count=len(multiple_paper_metadata),
            source=PaperSource.OPENALEX,
            query=query
        )

        # Mock all papers as unavailable
        mock_availability_results = [
            PaperAvailability(identifier=paper.identifier, available=False, sources=[])
            for paper in multiple_paper_metadata
        ]

        with patch('tools.searcher.OpenAlexRepository') as mock_repo_class, \
             patch('tools.searcher.batch_check_availability_async') as mock_availability, \
             patch('tools.searcher.prefetch_papers_background') as mock_prefetch:

            mock_repo = AsyncMock()
            mock_repo_class.return_value = mock_repo
            mock_repo.search_async.return_value = mock_search_result
            mock_availability.return_value = mock_availability_results

            result = await search_available_papers(query, limit=10)

            # Verify empty result due to availability filtering
            assert len(result.papers) == 0
            assert result.source == PaperSource.OPENALEX
            assert result.query == query

            # Verify availability check was called
            mock_availability.assert_called_once()

            # Verify prefetch was not called for unavailable papers
            mock_prefetch.assert_not_called()

    @pytest.mark.asyncio
    async def test_search_prefetch_disabled(self, multiple_paper_metadata, sample_availability_results):
        """
        Test search behavior when prefetching is disabled.

        Verifies that when prefetch_count is 0, prefetching is not triggered
        but all other functionality works normally.
        """
        query = "test query without prefetch"
        mock_search_result = SearchResult(
            papers=multiple_paper_metadata,
            total_count=len(multiple_paper_metadata),
            source=PaperSource.OPENALEX,
            query=query
        )

        with patch('tools.searcher.OpenAlexRepository') as mock_repo_class, \
             patch('tools.searcher.batch_check_availability_async') as mock_availability, \
             patch('tools.searcher.prefetch_papers_background') as mock_prefetch:

            mock_repo = AsyncMock()
            mock_repo_class.return_value = mock_repo
            mock_repo.search_async.return_value = mock_search_result
            mock_availability.return_value = sample_availability_results

            # Call with prefetch_count=0 (default)
            result = await search_available_papers(query, limit=10, prefetch_count=0)

            # Verify search and availability check worked
            mock_repo.search_async.assert_called_once()
            mock_availability.assert_called_once()

            # Verify prefetch was NOT called
            mock_prefetch.assert_not_called()

            # Verify result is still valid
            assert isinstance(result, SearchResult)
            assert len(result.papers) > 0

    @pytest.mark.asyncio
    async def test_search_result_limiting(self, sample_availability_results):
        """
        Test that results are properly limited to the requested count.

        Verifies that even when more papers are available, the result
        is limited to the specified limit.
        """
        query = "test query for limiting"
        limit = 2  # Small limit for testing

        # Create more papers than the limit
        many_papers = [
            PaperMetadata(identifier=f"paper-{i}", title=f"Paper {i}", source=PaperSource.OPENALEX)
            for i in range(5)
        ]

        mock_search_result = SearchResult(
            papers=many_papers,
            total_count=len(many_papers),
            source=PaperSource.OPENALEX,
            query=query
        )

        # Mock all papers as available
        mock_availability_results = [
            PaperAvailability(identifier=f"paper-{i}", available=True, sources=[PaperSource.OPENALEX])
            for i in range(5)
        ]

        with patch('tools.searcher.OpenAlexRepository') as mock_repo_class, \
             patch('tools.searcher.batch_check_availability_async') as mock_availability:

            mock_repo = AsyncMock()
            mock_repo_class.return_value = mock_repo
            mock_repo.search_async.return_value = mock_search_result
            mock_availability.return_value = mock_availability_results

            result = await search_available_papers(query, limit=limit)

            # Verify result is limited
            assert len(result.papers) == limit
            assert result.total_count == 5  # Total available count

            # Verify we got the first N papers
            for i in range(limit):
                assert result.papers[i].identifier == f"paper-{i}"


class TestFilterAvailablePapers:
    """Test cases for the _filter_available_papers helper function."""

    def test_filter_available_papers_success(self, multiple_paper_metadata):
        """
        Test filtering logic with successful availability results.

        Verifies that papers with positive availability results
        are retained in the filtered list.
        """
        availability_results = [
            PaperAvailability(identifier="10.1000/test.1", available=True, sources=[PaperSource.OPENALEX]),
            PaperAvailability(identifier="10.1000/test.2", available=True, sources=[PaperSource.ARXIV]),
            PaperAvailability(identifier="10.1000/test.3", available=True, sources=[PaperSource.UNPAYWALL])
        ]

        filtered_papers = _filter_available_papers(multiple_paper_metadata, availability_results)

        # All papers should be retained
        assert len(filtered_papers) == 3
        assert all(paper.identifier for paper in filtered_papers)

    def test_filter_available_papers_mixed_availability(self, multiple_paper_metadata):
        """
        Test filtering with mixed availability results.

        Verifies that only available papers are retained and
        unavailable papers are filtered out.
        """
        availability_results = [
            PaperAvailability(identifier="10.1000/test.1", available=True, sources=[PaperSource.OPENALEX]),
            PaperAvailability(identifier="10.1000/test.2", available=False, sources=[]),  # Not available
            PaperAvailability(identifier="10.1000/test.3", available=True, sources=[PaperSource.UNPAYWALL])
        ]

        filtered_papers = _filter_available_papers(multiple_paper_metadata, availability_results)

        # Only available papers should be retained
        assert len(filtered_papers) == 2
        assert filtered_papers[0].identifier == "10.1000/test.1"
        assert filtered_papers[1].identifier == "10.1000/test.3"

    def test_filter_available_papers_with_exceptions(self, multiple_paper_metadata):
        """
        Test filtering when availability checking results in exceptions.

        Verifies that papers with exception results are filtered out
        and processing continues with successful results.
        """
        availability_results = [
            PaperAvailability(identifier="10.1000/test.1", available=True, sources=[PaperSource.OPENALEX]),
            Exception("Network error checking availability"),  # Exception result
            PaperAvailability(identifier="10.1000/test.3", available=True, sources=[PaperSource.UNPAYWALL])
        ]

        filtered_papers = _filter_available_papers(multiple_paper_metadata, availability_results)

        # Papers with successful availability checks should be retained
        assert len(filtered_papers) == 2
        assert filtered_papers[0].identifier == "10.1000/test.1"
        assert filtered_papers[1].identifier == "10.1000/test.3"

    def test_filter_available_papers_all_unavailable(self, multiple_paper_metadata):
        """
        Test filtering when no papers are available.

        Verifies that empty list is returned when all papers
        are unavailable or have exception results.
        """
        availability_results = [
            PaperAvailability(identifier="10.1000/test.1", available=False, sources=[]),
            Exception("Network error"),
            PaperAvailability(identifier="10.1000/test.3", available=False, sources=[])
        ]

        filtered_papers = _filter_available_papers(multiple_paper_metadata, availability_results)

        # No papers should be retained
        assert len(filtered_papers) == 0

    def test_filter_available_papers_invalid_identifiers(self):
        """
        Test filtering behavior with papers that have invalid identifiers.

        Verifies that papers without valid identifiers are filtered out
        even if availability result is positive.
        """
        # Use mock papers to simulate invalid identifiers
        class MockPaper:
            def __init__(self, identifier, title):
                self.identifier = identifier
                self.title = title

        papers_with_invalid_ids = [
            MockPaper(None, "No ID"),
            MockPaper("", "Empty ID"),
            PaperMetadata(identifier="valid-id", title="Valid", source=PaperSource.OPENALEX)
        ]

        availability_results = [
            PaperAvailability(identifier="valid-id", available=True, sources=[PaperSource.OPENALEX]),
            PaperAvailability(identifier="valid-id", available=True, sources=[PaperSource.OPENALEX]),
            PaperAvailability(identifier="valid-id", available=True, sources=[PaperSource.OPENALEX])
        ]

        filtered_papers = _filter_available_papers(papers_with_invalid_ids, availability_results)

        # Only paper with valid identifier should be retained
        assert len(filtered_papers) == 1
        assert filtered_papers[0].identifier == "valid-id"

    def test_filter_available_papers_empty_input(self):
        """
        Test filtering with empty input lists.

        Verifies that empty inputs result in empty output without errors.
        """
        filtered_papers = _filter_available_papers([], [])
        assert len(filtered_papers) == 0

    def test_filter_available_papers_mismatched_lengths(self, multiple_paper_metadata):
        """
        Test filtering with mismatched input list lengths.

        Verifies that the function handles gracefully when paper and
        availability result lists have different lengths.
        """
        # Fewer availability results than papers
        availability_results = [
            PaperAvailability(identifier="10.1000/test.1", available=True, sources=[PaperSource.OPENALEX])
        ]

        filtered_papers = _filter_available_papers(multiple_paper_metadata, availability_results)

        # Should only process the paired items
        assert len(filtered_papers) == 1
        assert filtered_papers[0].identifier == "10.1000/test.1"


class TestSearchIntegrationScenarios:
    """Test cases for integration scenarios and edge cases."""

    @pytest.mark.asyncio
    async def test_search_multiplier_effect(self, sample_availability_results):
        """
        Test that search multiplier affects initial search size.

        Verifies that the search multiplier is correctly applied to
        compensate for filtering during availability checking.
        """
        query = "test search multiplier"
        limit = 5
        search_multiplier = 3

        mock_papers = [
            PaperMetadata(identifier=f"paper-{i}", title=f"Paper {i}", source=PaperSource.OPENALEX)
            for i in range(15)  # More than limit * multiplier
        ]

        mock_search_result = SearchResult(
            papers=mock_papers,
            total_count=len(mock_papers),
            source=PaperSource.OPENALEX,
            query=query
        )

        with patch('tools.searcher.OpenAlexRepository') as mock_repo_class, \
             patch('tools.searcher.batch_check_availability_async') as mock_availability:

            mock_repo = AsyncMock()
            mock_repo_class.return_value = mock_repo
            mock_repo.search_async.return_value = mock_search_result
            mock_availability.return_value = sample_availability_results

            await search_available_papers(query, limit=limit, search_multiplier=search_multiplier)

            # Verify search was called with multiplied limit
            mock_repo.search_async.assert_called_once_with(
                query, limit=limit * search_multiplier
            )

    @pytest.mark.asyncio
    async def test_search_error_propagation(self):
        """
        Test that errors from upstream services are properly propagated.

        Verifies that exceptions from OpenAlex or availability checking
        are not silently caught and are propagated to the caller.
        """
        query = "error inducing query"

        with patch('tools.searcher.OpenAlexRepository') as mock_repo_class:
            mock_repo = AsyncMock()
            mock_repo_class.return_value = mock_repo
            mock_repo.search_async.side_effect = Exception("OpenAlex service error")

            # Should propagate the exception
            with pytest.raises(Exception, match="OpenAlex service error"):
                await search_available_papers(query)

    @pytest.mark.asyncio
    async def test_search_availability_check_error_handling(self, multiple_paper_metadata):
        """
        Test handling of errors during availability checking.

        Verifies that if availability checking fails completely,
        the error is handled appropriately.
        """
        query = "availability check error"
        mock_search_result = SearchResult(
            papers=multiple_paper_metadata,
            total_count=len(multiple_paper_metadata),
            source=PaperSource.OPENALEX,
            query=query
        )

        with patch('tools.searcher.OpenAlexRepository') as mock_repo_class, \
             patch('tools.searcher.batch_check_availability_async') as mock_availability:

            mock_repo = AsyncMock()
            mock_repo_class.return_value = mock_repo
            mock_repo.search_async.return_value = mock_search_result
            mock_availability.side_effect = Exception("Availability service error")

            # Should propagate the availability check error
            with pytest.raises(Exception, match="Availability service error"):
                await search_available_papers(query)