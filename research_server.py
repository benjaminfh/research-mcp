#!/usr/bin/env python3
"""
Minimal MCP Server for Research Tools (search and fetch)

Exposes only the two tools required by OpenAI's specification:
1. search - Search for academic papers
2. fetch - Fetch full paper content

to run:
fastmcp run research_server.py --project path/to/research-mcp


NOTE: search() must return a list of papers with the following fields:
    - id
    - title
    - url
 and fetch() MUST return a paper with the following fields:
    - id
    - title
    - text
    - url
    - metadata

This is a requirement for the OpenAI Research Tools specification.

"""

import os
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from core.config import validate_config_startup
from auth import create_auth_provider
from tools.paper_fetcher.paper_fetcher_parallel import fetch_paper_by_identifier_async
from tools.searcher import search_available_papers
from core.models.enums import PaperStatus
from tools.base.dto import (
    SearchToolResult, 
    SearchToolResults, 
    FetchToolResult
)
import logging

logger = logging.getLogger(__name__)

# Validate configuration at startup
print("🚀 Starting research-server (MCP)...")
validate_config_startup(exit_on_error=True)

# Create authentication provider based on environment
auth = create_auth_provider()

# Configuration for prefetching
SEARCH_RESULTS = int(os.getenv("SEARCH_RESULTS", "40"))
SEARCH_RESULTS_MULTIPLIER = int(os.getenv("SEARCH_RESULTS_MULTIPLIER", "2"))
PREFETCH_TOP_N = int(os.getenv("PREFETCH_TOP_N", "5"))  # Default: prefetch top 5


server_instructions = """
This MCP server provides academic research paper search and retrieval capabilities
for chat and deep research connectors. Use the search tool to find relevant research
based on keyword search, then use the fetch tool to retrieve complete
document content with citations.
"""

mcp = FastMCP("research-server", version="1.0.0", auth=auth, instructions=server_instructions)


def _build_paper_url(paper) -> str:
    """
    Build the public URL for a paper from its typed identifiers.

    Coalesces in preference order - DOI link first, then the OpenAlex landing
    page - without ever moving one identifier scheme into another's field.
    Accepts anything carrying .doi / .openalex_id (Paper or PaperMetadata).

    Returns an empty string when no identifier yields a URL.
    """
    if paper.doi:
        # DOIs are stored bare (see PaperRepositoryBase._clean_doi)
        return f"https://doi.org/{paper.doi}"
    if paper.openalex_id:
        return paper.openalex_id
    return ""


def _build_fetch_metadata(paper) -> dict:
    """Build metadata dict from Paper object for fetch response."""
    metadata = {}

    # Add status information
    metadata["status"] = paper.status.value

    # In the parallel processing system, the paper.status IS the processing status
    metadata["processing_status"] = paper.status.value

    # Check if we have processed content (versioned format)
    if paper.has_processed_content:
        metadata["has_markdown"] = True

    # Status explanation for processing states
    if paper.status in [PaperStatus.QUEUED, PaperStatus.PROCESSING]:
        metadata["status_explanation"] = (
            "The PDF has been successfully downloaded and is being processed to extract "
            "structured content. This typically takes 15-60 seconds. Please try fetching "
            "again shortly to retrieve the fully parsed content."
        )

    if paper.pdf_path:
        metadata["pdf_available"] = True

    return metadata



@mcp.tool
async def search(query: str) -> str:
    f"""
    Search for academic papers from the OpenAlex database using natural language queries.

    This tool searches millions of academic papers and returns the most relevant 20 results.
    The system automatically prefetches the top 5 results in the background for faster
    subsequent fetching. Results are ranked by relevance and only include papers with
    available full-text PDFs.

    Args:
        query: Natural language search query (e.g., "machine learning transformers",
               "climate change carbon emissions", "CRISPR gene editing")

    Returns:
        JSON with 'results' array containing up to 20 papers, each with:
        - id: Unique identifier (DOI, arXiv ID, or OpenAlex ID) for use with fetch()
        - title: Paper title
        - url: Direct link to paper (DOI URL when available)
        - Additional metadata may include authors, publication year, venue

    Note: Top 5 results are automatically prefetched for faster content retrieval.
    """

    logger.info(f"[MCP][tool call][search] received request for query: {query}")

    # Reject early rather than searching on nothing. An empty query fans out to
    # an 80-result OpenAlex call, a per-paper availability check across every
    # repository, and background PDF download plus Docling processing of the top
    # 5 - all of it wasted. Returning no results would also tell the caller "no
    # papers matched", which is a different and misleading answer.
    if query is None or not query.strip():
        logger.warning("[MCP][tool call][search] rejected empty query")
        raise ToolError(
            "search requires a non-empty query. Provide the topic, title, or "
            "keywords to search for."
        )

    # Use upstream searcher module for all logic
    results = await search_available_papers(
        query=query,
        limit=SEARCH_RESULTS,
        search_multiplier=SEARCH_RESULTS_MULTIPLIER,
        prefetch_count=PREFETCH_TOP_N
    )

    logger.info(f"[MCP][tool call][search] found {len(results.papers)} papers with available PDFs")

    search_results = SearchToolResults(
        results=[
            SearchToolResult(
                id=paper.identifier,
                title=paper.title,
                url=_build_paper_url(paper),
            ) for paper in results.papers
        ]
    )

    logger.info(f"[MCP][tool call][search] returning results: {search_results.model_dump_json()}")
    return search_results.model_dump_json()


@mcp.tool
async def fetch(id: str) -> str:
    """
    Retrieve the full text content of a specific academic paper by its identifier.

    This tool fetches papers using their unique identifiers and returns the best available
    content. 

    Papers take time to process. The tool will wait a set period to try and return the full text in a single call.
    If the processing time is longer than the wait period, the tool will return an explanation of the processing status and no full text.

    Args:
        id: Paper identifier from a previous search tool result (must be exactly as returned by the search tool)

    Returns:
        JSON with paper content containing:
        - id: The provided identifier
        - title: Paper title
        - text: Full content (processed PDF text) OR abstract OR error message
        - url: Direct DOI link when available
        - metadata: Processing status and availability info including:
            * status: Paper status (found, processing, failed, etc.)
            * processing_status: PDF processing state (queued, processing, completed, failed)
            * source: Content source ("processed_pdf" or "abstract_only")
            * pdf_available: Boolean indicating if PDF was found
            * has_markdown: Boolean indicating if processed content exists
            * status_explanation: Human-readable status for pending processing

    Note: If processing_status is "queued" or "processing", try fetching again in 15-60
    seconds for fully processed content. The tool automatically downloads and processes
    PDFs when available.
    """
    logger.info(f"[MCP][tool call][fetch] received request for id: {id}")

    # An absent identifier is a caller bug, not a paper that could not be found.
    # Saying so is more useful than the "Unable to fetch content" result an empty
    # lookup would otherwise produce.
    if id is None or not id.strip():
        logger.warning("[MCP][tool call][fetch] rejected empty identifier")
        raise ToolError(
            "fetch requires a paper identifier. Use an id returned by the "
            "search tool."
        )

    # Use our existing paper fetcher (now returns Paper object)
    paper = await fetch_paper_by_identifier_async(id, wait_for_processing=True, max_wait_seconds=30)

    # Extract content (best available) - handle both old string format and new versioned format
    if paper.has_processed_content:
        # Get latest content (prefers rich over fast processing)
        content = paper.get_latest_content()
        text = content if content else paper.abstract or f"Processing in progress for paper {id}"
        metadata = {"source": "processed_pdf"}
    elif paper.abstract:
        text = f"Abstract:\n\n{paper.abstract}\n\n(Full text not available.)"
        metadata = {"source": "abstract_only"}
    else:
        text = f"Unable to fetch content for paper {id}"
        metadata = {"error": "Unknown error"}

    # Add all paper metadata
    metadata.update(_build_fetch_metadata(paper))

    # Return plain data - FastMCP will handle the MCP protocol wrapping
    fetch_result = FetchToolResult(
        id=paper.identifier,
        title=paper.title or "",
        text=text or "",
        url=_build_paper_url(paper),
        metadata=metadata or {}
    )

    logger.info(f"[MCP][tool call][fetch] returning results: {fetch_result}")
    return fetch_result.model_dump_json()


if __name__ == "__main__":
    # Check environment to determine transport
    environment = os.getenv("ENVIRONMENT", "localdev")

    if environment == "prod":
        # Production: Use HTTP transport
        print(f"Running in PRODUCTION mode with HTTP transport")
        mcp.run(
            transport="http",
            stateless_http=os.getenv("STATELESS_HTTP", "true").lower() == "true",
            host=os.getenv("MCP_HOST"),
            port=int(os.getenv("MCP_PORT")),
            path=os.getenv("MCP_PATH")
        )
    else:
        # Local development: Use stdio (default)
        print(f"Running in LOCAL DEVELOPMENT mode with stdio transport")
        mcp.run()