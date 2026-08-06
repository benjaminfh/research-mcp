"""
Unit tests for tools/base/dto.py transfer objects.

Focused on the doi field invariant, which has to hold on the way in from a
repository as well as on the persisted Paper entity.
"""

import pytest
from pydantic import ValidationError

from tools.base.dto import PaperMetadata


class TestPaperMetadataDoi:
    """Test cases for the doi field invariant on PaperMetadata."""

    def test_url_form_doi_is_normalised_to_bare(self):
        metadata = PaperMetadata(
            identifier="x",
            doi="https://doi.org/10.1038/nature12373"
        )
        assert metadata.doi == "10.1038/nature12373"

    def test_absent_doi_stays_none(self):
        assert PaperMetadata(identifier="x", doi=None).doi is None

    @pytest.mark.parametrize("foreign_identifier", [
        "https://openalex.org/W2741809807",  # OpenAlex ID
        "2103.12345",                        # arXiv ID
    ])
    def test_identifiers_from_other_schemes_are_rejected(self, foreign_identifier):
        """An OpenAlex or arXiv ID must never be storable in the doi field."""
        with pytest.raises(ValidationError):
            PaperMetadata(identifier="x", doi=foreign_identifier)

    def test_openalex_id_keeps_its_own_url_form(self):
        """Normalisation applies to doi only - openalex_id is a URL by nature."""
        metadata = PaperMetadata(
            identifier="x",
            openalex_id="https://openalex.org/W2741809807"
        )
        assert metadata.openalex_id == "https://openalex.org/W2741809807"

    def test_each_scheme_coexists_in_its_own_field(self):
        metadata = PaperMetadata(
            identifier="10.1038/nature12373",
            doi="10.1038/nature12373",
            arxiv_id="2301.00001",
            openalex_id="https://openalex.org/W123456789",
        )
        assert metadata.doi == "10.1038/nature12373"
        assert metadata.arxiv_id == "2301.00001"
        assert metadata.openalex_id == "https://openalex.org/W123456789"
