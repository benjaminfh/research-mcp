"""
Unit tests for core/models/paper.py Paper entity.

Tests the Paper domain model including validation, computed properties,
status transitions, content versioning, and metadata merging functionality.
"""

import pytest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch, mock_open
from pydantic import ValidationError

from core.models.paper import Paper, Author, ProcessedVersion, PaperProcessingDiagnostics
from core.models.enums import PaperStatus, PaperSource
from conftest import assert_valid_paper_entity


class TestPaperCreation:
    """Test cases for Paper entity creation and validation."""

    def test_paper_creation_and_validation(self):
        """
        Test Paper entity creation with proper field validation.

        Verifies that Paper instances are created correctly with all
        required and optional fields, and that validation works properly.
        """
        authors = [
            Author(name="Jane Doe", orcid="0000-0000-0000-0000"),
            Author(name="John Smith", affiliation="University of Test")
        ]

        paper = Paper(
            identifier="10.1000/test.doi.123",
            doi="10.1000/test.doi.123",
            arxiv_id="2301.00001",
            openalex_id="https://openalex.org/W123456789",
            title="Test Paper: Advanced Machine Learning",
            abstract="This is a comprehensive test abstract.",
            authors=authors,
            year=2023,
            venue="Test Conference 2023",
            citations_count=42,
            source=PaperSource.OPENALEX,
            status=PaperStatus.COMPLETED
        )

        # Verify all fields are set correctly
        assert paper.identifier == "10.1000/test.doi.123"
        assert paper.doi == "10.1000/test.doi.123"
        assert paper.arxiv_id == "2301.00001"
        assert paper.title == "Test Paper: Advanced Machine Learning"
        assert len(paper.authors) == 2
        assert paper.year == 2023
        assert paper.citations_count == 42
        assert paper.source == PaperSource.OPENALEX
        assert paper.status == PaperStatus.COMPLETED

        # Verify timestamps are set
        assert paper.created_at is not None
        assert paper.updated_at is not None
        assert paper.created_at <= paper.updated_at

        # Verify overall entity integrity
        assert_valid_paper_entity(paper)

    def test_paper_creation_minimal_fields(self):
        """
        Test Paper creation with only required fields.

        Verifies that Paper can be created with minimal information
        and defaults are properly applied.
        """
        paper = Paper(identifier="minimal-test-id")

        # Verify required field is set
        assert paper.identifier == "minimal-test-id"

        # Verify defaults
        assert paper.status == PaperStatus.DOI_NOT_FOUND
        assert paper.authors == []
        assert paper.citations_count == 0
        assert paper.processed_content is None

        # Verify timestamps
        assert paper.created_at is not None
        assert paper.updated_at is not None

        assert_valid_paper_entity(paper)

    def test_paper_year_validation(self):
        """
        Test year field validation rules.

        Verifies that invalid years (too old, too new) raise
        appropriate validation errors.
        """
        current_year = datetime.now().year

        # Test valid years
        valid_years = [1900, 2000, current_year, current_year + 1]
        for year in valid_years:
            paper = Paper(identifier=f"test-{year}", year=year)
            assert paper.year == year

        # Test invalid years
        invalid_years = [1899, current_year + 2, -1, 3000]
        for year in invalid_years:
            with pytest.raises(ValueError, match="Year .* is not reasonable"):
                Paper(identifier=f"test-invalid-{year}", year=year)

    def test_paper_pdf_path_validation(self):
        """
        Test PDF path validation ensures absolute paths.

        Verifies that relative paths are rejected and absolute
        paths are accepted.
        """
        # Test valid absolute path
        abs_path = "/absolute/path/to/paper.pdf"
        paper = Paper(identifier="test-abs-path", pdf_path=abs_path)
        assert paper.pdf_path == abs_path

        # Test invalid relative path
        rel_path = "relative/path/to/paper.pdf"
        with pytest.raises(ValueError, match="Path must be absolute"):
            Paper(identifier="test-rel-path", pdf_path=rel_path)

        # Test None path (should be allowed)
        paper_no_path = Paper(identifier="test-no-path", pdf_path=None)
        assert paper_no_path.pdf_path is None


class TestPaperStatusTransitions:
    """Test cases for paper status transitions and updates."""

    def test_paper_status_transitions(self):
        """
        Test valid status transitions and timestamp updates.

        Verifies that status changes work correctly and that
        updated_at timestamp is refreshed on modifications.
        """
        paper = Paper(
            identifier="test-status-transitions",
            status=PaperStatus.DOI_NOT_FOUND
        )

        original_updated_at = paper.updated_at

        # Wait a small amount to ensure timestamp difference
        import time
        time.sleep(0.01)

        # Update status
        paper.status = PaperStatus.QUEUED
        assert paper.status == PaperStatus.QUEUED

        # Verify timestamp was updated
        assert paper.updated_at > original_updated_at

    def test_paper_assignment_validation(self):
        """
        Test that validation triggers on field assignment.

        Verifies that Pydantic validation works when fields
        are assigned after object creation.
        """
        paper = Paper(identifier="test-assignment-validation")

        # Test valid assignment
        paper.year = 2023
        assert paper.year == 2023

        # Test invalid assignment
        with pytest.raises(ValueError, match="Year .* is not reasonable"):
            paper.year = 1800

    def test_timestamp_auto_update(self):
        """
        Test that updated_at timestamp auto-updates on modification.

        Verifies the field validator for updated_at works correctly
        and always sets current timestamp.
        """
        paper = Paper(identifier="test-timestamp-update")
        original_updated_at = paper.updated_at

        # Modify a field
        import time
        time.sleep(0.01)
        paper.title = "Updated Title"

        # Verify timestamp was updated
        assert paper.updated_at > original_updated_at


class TestPaperComputedProperties:
    """Test cases for computed properties and derived state."""

    def test_is_processed_property(self):
        """
        Test is_processed computed property.

        Verifies that papers with COMPLETED status are considered
        processed, while others are not.
        """
        # Test completed paper
        completed_paper = Paper(
            identifier="test-completed",
            status=PaperStatus.COMPLETED
        )
        assert completed_paper.is_processed is True

        # Test non-completed papers
        non_completed_statuses = [
            PaperStatus.DOI_NOT_FOUND,
            PaperStatus.QUEUED,
            PaperStatus.PROCESSING,
            PaperStatus.ERROR
        ]

        for status in non_completed_statuses:
            paper = Paper(identifier=f"test-{status.value}", status=status)
            assert paper.is_processed is False

    def test_has_pdf_property(self):
        """
        Test has_pdf computed property.

        Verifies that PDF availability is correctly determined
        based on path existence and validity.
        """
        # Test paper without PDF path
        no_pdf_paper = Paper(identifier="test-no-pdf")
        assert no_pdf_paper.has_pdf is False

        # Test paper with empty PDF path
        empty_pdf_paper = Paper(identifier="test-empty-pdf", pdf_path="")
        assert empty_pdf_paper.has_pdf is False

        # Test paper with non-existent PDF path
        fake_path = "/fake/path/that/does/not/exist.pdf"
        fake_pdf_paper = Paper(identifier="test-fake-pdf", pdf_path=fake_path)
        assert fake_pdf_paper.has_pdf is False

        # Test paper with existing PDF path (mocked)
        real_path = "/real/path/to/paper.pdf"
        with patch('pathlib.Path.exists', return_value=True):
            real_pdf_paper = Paper(identifier="test-real-pdf", pdf_path=real_path)
            assert real_pdf_paper.has_pdf is True

    def test_has_metadata_property(self):
        """
        Test has_metadata computed property.

        Verifies that metadata availability is correctly determined
        based on title and abstract presence.
        """
        # Test paper without metadata
        no_metadata_paper = Paper(identifier="test-no-metadata")
        assert no_metadata_paper.has_metadata is False

        # Test paper with title only
        title_only_paper = Paper(
            identifier="test-title-only",
            title="Test Title"
        )
        assert title_only_paper.has_metadata is True

        # Test paper with abstract only
        abstract_only_paper = Paper(
            identifier="test-abstract-only",
            abstract="Test abstract"
        )
        assert abstract_only_paper.has_metadata is True

        # Test paper with both title and abstract
        full_metadata_paper = Paper(
            identifier="test-full-metadata",
            title="Test Title",
            abstract="Test abstract"
        )
        assert full_metadata_paper.has_metadata is True

    def test_is_fetchable_status_property(self):
        """
        Test is_fetchable_status computed property.

        Verifies that papers with fetchable statuses are identified
        correctly vs those that indicate unavailability.
        """
        # Test non-fetchable statuses
        non_fetchable_statuses = [
            PaperStatus.DOI_NOT_FOUND,
            PaperStatus.NO_PDF_ACCESS,
            PaperStatus.METADATA_AVAILABLE
        ]

        for status in non_fetchable_statuses:
            paper = Paper(identifier=f"test-{status.value}", status=status)
            assert paper.is_fetchable_status is False

        # Test fetchable statuses
        fetchable_statuses = [
            PaperStatus.PDF_DOWNLOADED,
            PaperStatus.QUEUED,
            PaperStatus.PROCESSING,
            PaperStatus.COMPLETED,
            PaperStatus.ERROR,
            PaperStatus.DOWNLOAD_FAILED
        ]

        for status in fetchable_statuses:
            paper = Paper(identifier=f"test-{status.value}", status=status)
            assert paper.is_fetchable_status is True

    def test_should_have_source_property(self):
        """
        Test should_have_source computed property.

        Verifies that papers with fetchable statuses but no source
        are flagged as needing a source.
        """
        # Test fetchable status without source
        fetchable_no_source = Paper(
            identifier="test-fetchable-no-source",
            status=PaperStatus.COMPLETED,
            source=None
        )
        assert fetchable_no_source.should_have_source is True

        # Test fetchable status with source
        fetchable_with_source = Paper(
            identifier="test-fetchable-with-source",
            status=PaperStatus.COMPLETED,
            source=PaperSource.OPENALEX
        )
        assert fetchable_with_source.should_have_source is False

        # Test non-fetchable status without source
        non_fetchable_no_source = Paper(
            identifier="test-non-fetchable-no-source",
            status=PaperStatus.DOI_NOT_FOUND,
            source=None
        )
        assert non_fetchable_no_source.should_have_source is False

    def test_authors_string_property(self):
        """
        Test authors_string formatted output.

        Verifies that author lists are properly formatted
        into readable strings.
        """
        # Test paper without authors
        no_authors_paper = Paper(identifier="test-no-authors")
        assert no_authors_paper.authors_string == "Unknown authors"

        # Test paper with single author
        single_author_paper = Paper(
            identifier="test-single-author",
            authors=[Author(name="Jane Doe")]
        )
        assert single_author_paper.authors_string == "Jane Doe"

        # Test paper with multiple authors
        multi_author_paper = Paper(
            identifier="test-multi-authors",
            authors=[
                Author(name="Jane Doe"),
                Author(name="John Smith"),
                Author(name="Alice Johnson")
            ]
        )
        assert multi_author_paper.authors_string == "Jane Doe, John Smith, Alice Johnson"


class TestProcessedContentVersioning:
    """Test cases for versioned content storage and retrieval."""

    def test_has_processed_content_property(self):
        """
        Test has_processed_content computed property.

        Verifies that processed content availability is correctly
        determined based on the presence of ProcessedVersion entries.
        """
        # Test paper without processed content
        no_content_paper = Paper(identifier="test-no-content")
        assert no_content_paper.has_processed_content is False

        # Test paper with empty processed content list
        empty_content_paper = Paper(
            identifier="test-empty-content",
            processed_content=[]
        )
        assert empty_content_paper.has_processed_content is False

        # Test paper with processed content
        content_paper = Paper(
            identifier="test-with-content",
            processed_content=[
                ProcessedVersion(
                    processor_name="fast",
                    content="Fast processed content",
                    timestamp=datetime.now(timezone.utc)
                )
            ]
        )
        assert content_paper.has_processed_content is True

    def test_get_content_by_processor(self):
        """
        Test content retrieval by processor name.

        Verifies that specific processor versions can be retrieved
        correctly from the versioned content list.
        """
        fast_version = ProcessedVersion(
            processor_name="fast",
            content="Fast processor content",
            timestamp=datetime.now(timezone.utc)
        )

        rich_version = ProcessedVersion(
            processor_name="rich",
            content="Rich processor content with formulas",
            timestamp=datetime.now(timezone.utc)
        )

        paper = Paper(
            identifier="test-versioned-content",
            processed_content=[fast_version, rich_version]
        )

        # Test retrieving specific processor content
        assert paper.get_content_by_processor("fast") == "Fast processor content"
        assert paper.get_content_by_processor("rich") == "Rich processor content with formulas"

        # Test retrieving non-existent processor
        assert paper.get_content_by_processor("nonexistent") is None

    def test_get_content_by_processor_dict_format(self):
        """
        Test content retrieval with dict format (backward compatibility).

        Verifies that content stored as dicts (legacy format) can still
        be retrieved correctly.
        """
        # Test with dict format for backward compatibility
        paper_dict_content = Paper(
            identifier="test-dict-content",
            processed_content=[
                {
                    "processor_name": "fast",
                    "content": "Dict format content",
                    "timestamp": datetime.now(timezone.utc).isoformat()
                }
            ]
        )

        # Should work with dict format too
        content = paper_dict_content.get_content_by_processor("fast")
        assert content == "Dict format content"

    def test_get_latest_content(self):
        """
        Test retrieval of most recent content.

        Verifies that the latest processed content is returned
        correctly from the versioned list.
        """
        older_version = ProcessedVersion(
            processor_name="fast",
            content="Older content",
            timestamp=datetime.now(timezone.utc) - timedelta(hours=1)
        )

        newer_version = ProcessedVersion(
            processor_name="rich",
            content="Newer content",
            timestamp=datetime.now(timezone.utc)
        )

        paper = Paper(
            identifier="test-latest-content",
            processed_content=[older_version, newer_version]
        )

        # Should return the last item in the list (assuming chronological order)
        latest_content = paper.get_latest_content()
        assert latest_content == "Newer content"

    def test_get_latest_content_dict_format(self):
        """
        Test latest content retrieval with dict format.

        Verifies backward compatibility with dict-based content storage.
        """
        paper_dict_latest = Paper(
            identifier="test-dict-latest",
            processed_content=[
                {
                    "processor_name": "fast",
                    "content": "Latest dict content",
                    "timestamp": datetime.now(timezone.utc).isoformat()
                }
            ]
        )

        latest_content = paper_dict_latest.get_latest_content()
        assert latest_content == "Latest dict content"

    def test_get_latest_content_empty(self):
        """
        Test latest content retrieval with no content.

        Verifies that None is returned when no processed content exists.
        """
        empty_paper = Paper(identifier="test-empty-latest")
        assert empty_paper.get_latest_content() is None

        none_paper = Paper(identifier="test-none-latest", processed_content=None)
        assert none_paper.get_latest_content() is None


class TestPaperMerging:
    """Test cases for metadata merging functionality."""

    def test_merge_from_basic(self):
        """
        Test basic metadata merging from another paper.

        Verifies that merge_from creates a new Paper with values
        from the other paper filling in None values.
        """
        base_paper = Paper(
            identifier="test-merge-base",
            title="Base Title",
            year=None,  # Missing year
            abstract=None,  # Missing abstract
            source=PaperSource.OPENALEX
        )

        enrichment_paper = Paper(
            identifier="test-merge-enrichment",
            title="Different Title",  # Should not override
            year=2023,  # Should be added
            abstract="Enrichment abstract",  # Should be added
            source=PaperSource.ARXIV,  # Should not override
            venue="Test Venue"  # Should be added
        )

        merged_paper = base_paper.merge_from(enrichment_paper)

        # Verify merge behavior
        assert merged_paper.identifier == "test-merge-base"  # Base preserved
        assert merged_paper.title == "Base Title"  # Base preserved (not None)
        assert merged_paper.year == 2023  # Added from enrichment
        assert merged_paper.abstract == "Enrichment abstract"  # Added from enrichment
        assert merged_paper.source == PaperSource.OPENALEX  # Base preserved
        assert merged_paper.venue == "Test Venue"  # Added from enrichment

        # Verify original papers are unchanged
        assert base_paper.year is None
        assert base_paper.abstract is None

    def test_merge_from_empty_lists(self):
        """
        Test merging behavior with empty lists.

        Verifies that empty lists in base paper are filled
        with non-empty lists from enrichment paper.
        """
        base_paper = Paper(
            identifier="test-merge-lists",
            authors=[],  # Empty list
            title="Base Title"
        )

        enrichment_paper = Paper(
            identifier="test-merge-lists-enrichment",
            authors=[Author(name="Enrichment Author")],  # Non-empty list
            title="Different Title"
        )

        merged_paper = base_paper.merge_from(enrichment_paper)

        # Verify list merging
        assert len(merged_paper.authors) == 1
        assert merged_paper.authors[0].name == "Enrichment Author"
        assert merged_paper.title == "Base Title"  # Base preserved

    def test_merge_from_preserves_existing_values(self):
        """
        Test that merge preserves existing non-None values.

        Verifies that merge_from doesn't override existing
        values with new ones from the enrichment paper.
        """
        base_paper = Paper(
            identifier="test-preserve-values",
            title="Original Title",
            year=2022,
            abstract="Original Abstract"
        )

        enrichment_paper = Paper(
            identifier="test-preserve-enrichment",
            title="New Title",
            year=2023,
            abstract="New Abstract",
            venue="New Venue"  # This should be added
        )

        merged_paper = base_paper.merge_from(enrichment_paper)

        # Verify existing values preserved
        assert merged_paper.title == "Original Title"
        assert merged_paper.year == 2022
        assert merged_paper.abstract == "Original Abstract"

        # Verify new value added
        assert merged_paper.venue == "New Venue"

    def test_merge_from_validation(self):
        """
        Test that merged papers still pass validation.

        Verifies that the merge process produces valid Paper
        instances that pass all validation rules.
        """
        base_paper = Paper(
            identifier="test-merge-validation",
            year=None
        )

        enrichment_paper = Paper(
            identifier="test-merge-validation-enrichment",
            year=2023,
            title="Valid Title"
        )

        merged_paper = base_paper.merge_from(enrichment_paper)

        # Verify merged paper passes validation
        assert_valid_paper_entity(merged_paper)
        assert merged_paper.year == 2023
        assert merged_paper.title == "Valid Title"


class TestPaperToolDump:
    """Test cases for model_dump_tool method."""

    def test_model_dump_tool_basic(self):
        """
        Test model_dump_tool returns correct format.

        Verifies that the tool format matches expectations
        for MCP tool responses.
        """
        paper = Paper(
            identifier="test-tool-dump",
            title="Test Paper Title",
            abstract="Test abstract content",
            pdf_url="https://example.com/paper.pdf"
        )

        tool_data = paper.model_dump_tool()

        # Verify required fields
        assert tool_data["id"] == "test-tool-dump"
        assert tool_data["title"] == "Test Paper Title"
        assert tool_data["text"] == "Test abstract content"
        assert tool_data["url"] == "https://example.com/paper.pdf"

    def test_model_dump_tool_missing_fields(self):
        """
        Test model_dump_tool with missing optional fields.

        Verifies that missing fields are handled gracefully
        with appropriate defaults.
        """
        minimal_paper = Paper(identifier="test-minimal-dump")

        tool_data = minimal_paper.model_dump_tool()

        # Verify handling of missing fields
        assert tool_data["id"] == "test-minimal-dump"
        assert tool_data["title"] == ""  # Should default to empty string
        assert tool_data["text"] == ""   # Should default to empty string
        assert tool_data["url"] is None  # Should be None for missing PDF URL


class TestPaperIdentifierFields:
    """Test cases for identifier field invariants on Paper."""

    def test_url_form_doi_is_normalised_to_bare(self):
        paper = Paper(identifier="x", doi="https://doi.org/10.1038/nature12373")
        assert paper.doi == "10.1038/nature12373"

    def test_absent_doi_stays_none(self):
        assert Paper(identifier="x", doi=None).doi is None

    @pytest.mark.parametrize("foreign_identifier", [
        "https://openalex.org/W2741809807",  # OpenAlex ID
        "2103.12345",                        # arXiv ID
    ])
    def test_identifiers_from_other_schemes_are_rejected(self, foreign_identifier):
        """An OpenAlex or arXiv ID must never be storable in the doi field."""
        with pytest.raises(ValidationError):
            Paper(identifier="x", doi=foreign_identifier)

    def test_doi_is_validated_on_assignment_not_only_creation(self):
        paper = Paper(identifier="x", doi="10.1/a")
        paper.doi = "https://doi.org/10.2/b"
        assert paper.doi == "10.2/b"

    def test_each_scheme_coexists_in_its_own_field(self):
        paper = Paper(
            identifier="10.1038/nature12373",
            doi="10.1038/nature12373",
            arxiv_id="2301.00001",
            openalex_id="https://openalex.org/W123456789",
        )
        assert paper.doi == "10.1038/nature12373"
        assert paper.arxiv_id == "2301.00001"
        assert paper.openalex_id == "https://openalex.org/W123456789"


class TestPaperUnknownFields:
    """Test cases for the unknown-field guard on Paper."""

    def test_unknown_field_is_rejected_loudly(self):
        """
        SQLModel table models discard unknown keys before validation runs, so
        __init__ checks them itself. published_date is the field that actually
        regressed - it was passed on every paper creation and never stored.
        """
        with pytest.raises(TypeError) as exc_info:
            Paper(identifier="x", published_date="2013-01-01")

        assert "published_date" in str(exc_info.value)

    def test_known_fields_are_still_accepted(self):
        paper = Paper(identifier="x", title="Test", year=2013)
        assert paper.title == "Test"
        assert paper.year == 2013


class TestAuthorModel:
    """Test cases for the Author model."""

    def test_author_creation(self):
        """
        Test Author model creation and string representation.

        Verifies that Author instances are created correctly
        and string representation works.
        """
        author = Author(
            name="Jane Doe",
            orcid="0000-0000-0000-0000",
            affiliation="University of Test"
        )

        assert author.name == "Jane Doe"
        assert author.orcid == "0000-0000-0000-0000"
        assert author.affiliation == "University of Test"
        assert str(author) == "Jane Doe"

    def test_author_minimal(self):
        """
        Test Author creation with minimal required fields.

        Verifies that only name is required for Author creation.
        """
        minimal_author = Author(name="John Smith")

        assert minimal_author.name == "John Smith"
        assert minimal_author.orcid is None
        assert minimal_author.affiliation is None
        assert str(minimal_author) == "John Smith"


class TestProcessedVersionModel:
    """Test cases for the ProcessedVersion model."""

    def test_processed_version_creation(self):
        """
        Test ProcessedVersion model creation.

        Verifies that ProcessedVersion instances store
        versioned content correctly.
        """
        timestamp = datetime.now(timezone.utc)
        version = ProcessedVersion(
            processor_name="rich",
            content="# Rich Content\n\nProcessed with formulas",
            markdown_path="/path/to/content.md",
            timestamp=timestamp
        )

        assert version.processor_name == "rich"
        assert "Rich Content" in version.content
        assert version.markdown_path == "/path/to/content.md"
        assert version.timestamp == timestamp

    def test_processed_version_minimal(self):
        """
        Test ProcessedVersion with minimal required fields.

        Verifies that optional fields can be None while
        required fields are properly validated.
        """
        timestamp = datetime.now(timezone.utc)
        minimal_version = ProcessedVersion(
            processor_name="fast",
            timestamp=timestamp
        )

        assert minimal_version.processor_name == "fast"
        assert minimal_version.content is None
        assert minimal_version.markdown_path is None
        assert minimal_version.timestamp == timestamp