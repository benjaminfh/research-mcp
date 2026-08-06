"""
Unit tests for tools/unpaywall/unpaywall.py configuration gating.

Unpaywall's API requires an email parameter, so without UNPAYWALL_EMAIL there is
no request that can be made. These tests pin the behaviour that the source is
left out rather than registered and failing on every lookup.
"""

import pytest

from core.models.enums import PaperSource
from tools.unpaywall import unpaywall as unpaywall_module
from tools.unpaywall.unpaywall import UnpaywallRepository
from tools.paper_fetcher.paper_fetcher_parallel import available_repository_map


class TestUnpaywallIsConfigured:
    """Test cases for the is_configured gate."""

    def test_configured_when_email_is_set(self, monkeypatch):
        monkeypatch.setattr(unpaywall_module, "UNPAYWALL_EMAIL", "someone@example.org")
        assert UnpaywallRepository.is_configured() is True

    @pytest.mark.parametrize("unset_value", [None, ""])
    def test_not_configured_when_email_is_missing(self, monkeypatch, unset_value):
        monkeypatch.setattr(unpaywall_module, "UNPAYWALL_EMAIL", unset_value)
        assert UnpaywallRepository.is_configured() is False


class TestUnpaywallCalledUnconfigured:
    """Test cases for the guard on the lookup path."""

    @pytest.mark.asyncio
    async def test_lookup_without_email_raises_rather_than_returning_none(self, monkeypatch):
        """
        Returning None here would be indistinguishable from "this paper has no
        open access copy", which is a different and wrong answer. Reaching this
        point unconfigured is a wiring bug and has to surface as one.
        """
        monkeypatch.setattr(unpaywall_module, "UNPAYWALL_EMAIL", None)

        with pytest.raises(RuntimeError, match="UNPAYWALL_EMAIL"):
            await UnpaywallRepository()._get_metadata_impl("10.1038/nature12373")


class TestRepositoryMapRegistration:
    """Test cases for how the repository map reflects source configuration."""

    def test_unpaywall_is_registered_exactly_when_configured(self):
        """The map and the gate cannot disagree, whichever way the env is set."""
        registered = PaperSource.UNPAYWALL in available_repository_map
        assert registered is UnpaywallRepository.is_configured()

    def test_sources_that_need_no_extra_config_are_always_registered(self):
        for source in (PaperSource.OPENALEX, PaperSource.ARXIV, PaperSource.PDF_MIRROR):
            assert source in available_repository_map

    def test_openalex_keeps_first_download_priority(self):
        """Map insertion order is download priority - OpenAlex stays first."""
        assert list(available_repository_map)[0] == PaperSource.OPENALEX
