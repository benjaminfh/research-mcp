"""
Orchestrates academic paper search with availability checking and prefetching.
Clean separation between search, availability, filtering, and prefetching concerns.
"""

from typing import Dict, Any, List
from tools.openalex.openalex import OpenAlexRepository
from tools.paper_fetcher.paper_fetcher_parallel import batch_check_availability_async, prefetch_papers_background
from tools.base.dto import PaperMetadata, SearchResult, ToolSearchItem

import logging
logger = logging.getLogger(__name__)


def _filter_available_papers(papers: List[PaperMetadata], availability_results: list) -> List[PaperMetadata]:
    """Filter to available papers only and format for output."""
    available_papers = []
    for paper, avail_result in zip(papers, availability_results):
        # Skip if there was an error checking availability
        if isinstance(avail_result, Exception):
            continue

        # Skip if paper is not available
        if not avail_result.available:
            continue

        # Format paper for output
        if paper.identifier:
            available_papers.append(paper)

    return available_papers


async def search_available_papers(
    query: str,
    limit: int = 10,
    search_multiplier: int = 2,
    prefetch_count: int = 0
) -> SearchResult:
    """
    Search for available academic papers with optional prefetching.

    Args:
        query: Search query string
        limit: Number of final results to return
        search_multiplier: Multiplier for initial search to account for filtering
        prefetch_count: Number of top papers to prefetch in background

    Returns:
        List of formatted paper results
    """
    # Get search results with multiplier to account for filtering
    openalex_repo = OpenAlexRepository()
    raw_search_results = await openalex_repo.search_async(query, limit=limit * search_multiplier)
    # Convert PaperMetadata objects to dicts for compatibility
    papers = [paper for paper in raw_search_results.papers] if raw_search_results.papers else []

    if not papers:
        return SearchResult.empty_search_result(source=raw_search_results.source, query=raw_search_results.query)

    # TODO: identifier validation should happen further upstream!!
    # Validate paper identifiers and filter out papers with null/empty IDs
    valid_papers = []
    for paper in papers:
        if not paper.identifier or paper.identifier == "":
            logger.error(f"Paper missing identifier, skipping: {paper.title}")
            continue
        valid_papers.append(paper)

    papers = valid_papers
    if not papers:
        logger.warning("All papers filtered out due to missing metadata")
        return SearchResult.empty_search_result(
            source=raw_search_results.source, query=raw_search_results.query, error="All papers filtered out due to missing metadata")

    # Check availability for all papers concurrently
    availability_results = await batch_check_availability_async(papers)
    logger.info(f"Availability results: {[ar.model_dump_json(indent=4) for ar in availability_results]}")

    # Filter to available papers only
    available_papers = _filter_available_papers(papers, availability_results)

    # Take top N for results
    logger.debug(f"Creating SearchResult with {len(available_papers)} papers")
    # logger.debug(f"First paper type: {type(available_papers[0]) if available_papers else 'None'}")
    final_results = SearchResult(
        papers=available_papers[:limit],
        total_count=len(available_papers),
        source=raw_search_results.source,
        query=raw_search_results.query
    )

    # Fire background prefetching if enabled
    if prefetch_count > 0:
        prefetch_papers_background(final_results.papers, prefetch_count)

    # Return clean results without internal metadata
    return final_results