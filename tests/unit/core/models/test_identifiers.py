"""
Unit tests for core/models/identifiers.py canonical identifier forms.

Tests DOI normalisation and detection, which underpin the invariant that each
identifier scheme is stored only in its own field.
"""

import pytest

from core.models.identifiers import normalize_doi, is_doi, DOI_URL_PREFIXES


class TestNormalizeDoi:
    """Test cases for normalize_doi."""

    @pytest.mark.parametrize("raw", [
        "10.1038/nature12373",
        "https://doi.org/10.1038/nature12373",
        "http://doi.org/10.1038/nature12373",
        "https://dx.doi.org/10.1038/nature12373",
        "http://dx.doi.org/10.1038/nature12373",
    ])
    def test_all_url_forms_reduce_to_the_same_bare_doi(self, raw):
        """Every supported URL form collapses to one canonical value."""
        assert normalize_doi(raw) == "10.1038/nature12373"

    def test_every_declared_prefix_is_actually_stripped(self):
        """DOI_URL_PREFIXES and the stripping logic cannot drift apart."""
        for prefix in DOI_URL_PREFIXES:
            assert normalize_doi(f"{prefix}10.1/x") == "10.1/x"

    def test_prefix_matching_is_case_insensitive(self):
        assert normalize_doi("HTTPS://DOI.ORG/10.1038/nature12373") == "10.1038/nature12373"

    def test_doi_suffix_case_is_preserved(self):
        """Only the prefix is case-folded - DOI suffixes are case sensitive."""
        assert normalize_doi("https://doi.org/10.1038/NaTuRe12373") == "10.1038/NaTuRe12373"

    def test_surrounding_whitespace_is_stripped(self):
        assert normalize_doi("  10.1038/nature12373  ") == "10.1038/nature12373"

    def test_non_doi_input_is_returned_unchanged(self):
        """normalize_doi strips prefixes only - judging validity is is_doi's job."""
        assert normalize_doi("https://openalex.org/W123") == "https://openalex.org/W123"


class TestIsDoi:
    """Test cases for is_doi."""

    @pytest.mark.parametrize("identifier", [
        "10.1038/nature12373",
        "10.1/x",
    ])
    def test_bare_dois_are_recognised(self, identifier):
        assert is_doi(identifier) is True

    @pytest.mark.parametrize("identifier", [
        "https://doi.org/10.1038/nature12373",  # URL form is not the bare form
        "https://openalex.org/W2741809807",     # OpenAlex ID
        "2103.12345",                           # arXiv ID
        "10.1038",                              # registrant with no suffix
        "",
    ])
    def test_anything_that_is_not_a_bare_doi_is_rejected(self, identifier):
        assert is_doi(identifier) is False
