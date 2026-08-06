"""
Canonical forms for paper identifiers.

Each identifier scheme has exactly one storage format, and one scheme is never
stored in another scheme's field. Normalising here - rather than at each call
site - keeps that invariant true for every producer.

This module deliberately has no dependencies so both core.models and tools can
import it.
"""

DOI_URL_PREFIXES = (
    "https://doi.org/",
    "http://doi.org/",
    "https://dx.doi.org/",
    "http://dx.doi.org/",
)


def normalize_doi(doi: str) -> str:
    """
    Reduce a DOI to its bare canonical form.

    Converts https://doi.org/10.1038/nature12373 to 10.1038/nature12373.
    A DOI already in bare form is returned unchanged.

    Args:
        doi: DOI in URL or bare form

    Returns:
        The bare DOI
    """
    doi = doi.strip()
    lowered = doi.lower()
    for prefix in DOI_URL_PREFIXES:
        if lowered.startswith(prefix):
            return doi[len(prefix):]
    return doi


def is_doi(identifier: str) -> bool:
    """
    Check whether an identifier is a DOI in bare form (10.xxxx/yyyy).

    Args:
        identifier: The identifier to test

    Returns:
        True if the identifier is a bare DOI
    """
    return identifier.startswith("10.") and "/" in identifier
