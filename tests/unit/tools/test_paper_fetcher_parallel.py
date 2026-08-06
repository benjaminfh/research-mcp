"""
Unit tests for tools/paper_fetcher/paper_fetcher_parallel.py entity creation.

Covers the PaperMetadata to Paper conversion, which previously dropped every
typed identifier on the floor.
"""

import pytest
from unittest.mock import AsyncMock, patch

from core.models.paper import Paper
from core.models.enums import PaperSource, PaperStatus
from tools.base.dto import PaperMetadata
from tools.paper_fetcher import paper_fetcher_parallel


@pytest.fixture
def openalex_metadata():
    """Metadata shaped like what OpenAlexRepository produces for a paper with a DOI."""
    return PaperMetadata(
        identifier="10.1038/nature12373",
        title="Test Paper",
        abstract="Test abstract",
        doi="10.1038/nature12373",
        openalex_id="https://openalex.org/W2741809807",
        pdf_url="https://example.org/paper.pdf",
        year=2013,
        citation_count=42,
        source=PaperSource.OPENALEX,
    )


def _no_existing_paper():
    """Force the create branch by making the parallel-system lookup find nothing."""
    return patch.object(
        paper_fetcher_parallel,
        "_get_paper_from_parallel_system",
        new=AsyncMock(return_value=None),
    )


class TestGetOrCreatePaper:
    """Test cases for _get_or_create_paper metadata conversion."""

    @pytest.mark.asyncio
    async def test_typed_identifiers_survive_the_conversion(self, openalex_metadata):
        """
        Every scheme carried by PaperMetadata has to reach the Paper.

        These were previously never copied, leaving doi, arxiv_id, openalex_id
        and pdf_url permanently null on every persisted paper.
        """
        with _no_existing_paper():
            paper = await paper_fetcher_parallel._get_or_create_paper(
                openalex_metadata.identifier, openalex_metadata
            )

        assert paper.identifier == "10.1038/nature12373"
        assert paper.doi == "10.1038/nature12373"
        assert paper.openalex_id == "https://openalex.org/W2741809807"
        assert paper.pdf_url == "https://example.org/paper.pdf"
        assert paper.year == 2013
        assert paper.citations_count == 42
        assert paper.status == PaperStatus.METADATA_AVAILABLE

    @pytest.mark.asyncio
    async def test_absent_citation_count_becomes_zero(self):
        """citations_count is non-optional on Paper, so None has to become 0."""
        metadata = PaperMetadata(identifier="10.1/x", doi="10.1/x", citation_count=None)

        with _no_existing_paper():
            paper = await paper_fetcher_parallel._get_or_create_paper("10.1/x", metadata)

        assert paper.citations_count == 0

    @pytest.mark.asyncio
    async def test_paper_is_minimal_when_no_metadata_supplied(self):
        with _no_existing_paper():
            paper = await paper_fetcher_parallel._get_or_create_paper("10.1/x", None)

        assert paper.identifier == "10.1/x"
        assert paper.status == PaperStatus.DOI_NOT_FOUND
        assert paper.doi is None

    @pytest.mark.asyncio
    async def test_existing_paper_is_returned_untouched(self, openalex_metadata):
        """A paper already known to the parallel system is not rebuilt from metadata."""
        existing = Paper(
            identifier="10.1038/nature12373",
            title="Already Processed",
            status=PaperStatus.COMPLETED,
        )

        with patch.object(
            paper_fetcher_parallel,
            "_get_paper_from_parallel_system",
            new=AsyncMock(return_value=existing),
        ):
            paper = await paper_fetcher_parallel._get_or_create_paper(
                openalex_metadata.identifier, openalex_metadata
            )

        assert paper is existing
        assert paper.title == "Already Processed"
