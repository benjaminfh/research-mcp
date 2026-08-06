"""
Parallel paper fetching using the new parallel processing system.
Drop-in replacement for paper_fetcher.py with same external interface.
"""

import logging
import os
import time
import asyncio
from typing import Dict, Any, Optional, List

from core.parallel_processing.job_management.db_accessor import get_parallel_db
from core.parallel_processing import get_parallel_queue_manager, JobType
from core.models.enums import JobStatus
from sqlmodel import Session, select
from tools.base.dto import PaperMetadata, PaperAvailability
from tools.base import PaperRepositoryBase
from core.models.paper import Paper
from core.models.enums import PaperStatus, PaperSource
from tools.openalex.openalex import OpenAlexRepository
from tools.unpaywall.unpaywall import UnpaywallRepository
from tools.arxiv.arxiv import ArXivRepository
from tools.pdf_mirrors.pdf_mirrors import PDFMirrorsRepository

logger = logging.getLogger(__name__)


# Configuration for smart waiting
SMALL_FILE_THRESHOLD_MB = 5  # Files under 5MB wait for immediate processing
DEFAULT_PROCESSING_RATE_SECONDS_PER_MB = 3  # Default estimate if no historical data
MAX_WAIT_TIME = 30  # Maximum time to wait for small files (seconds)
POLL_INTERVAL = 1  # How often to check status when polling (seconds)

# Map PaperSource enum to repository instances.
#
# Insertion order is download priority - _download_pdf_from_sources walks
# availability.sources, which is built by iterating this map.
#
# A source that cannot be used is left out entirely rather than registered and
# failing on every call. That keeps "no PDF found here" meaning what it says.
available_repository_map: Dict[PaperSource, PaperRepositoryBase] = {
    PaperSource.OPENALEX: OpenAlexRepository(),
}

if UnpaywallRepository.is_configured():
    available_repository_map[PaperSource.UNPAYWALL] = UnpaywallRepository()
else:
    logger.warning(
        "Unpaywall source disabled: UNPAYWALL_EMAIL is not set. Open access PDFs "
        "that only Unpaywall can resolve will not be found. Set UNPAYWALL_EMAIL "
        "to enable it."
    )

available_repository_map[PaperSource.ARXIV] = ArXivRepository()
available_repository_map[PaperSource.PDF_MIRROR] = PDFMirrorsRepository()

async def _wait_for_processing_parallel(
    job_id: str,
    max_wait_seconds: float = MAX_WAIT_TIME,
) -> tuple[bool, Optional[Dict[str, Any]]]:
    """
    Wait for a parallel processing job to complete.

    Args:
        job_id: Job ID from parallel processing system
        identifier: Paper identifier
        max_wait_seconds: Maximum time to wait

    Returns:
        (completed, job_status) - completed is True only if processing finished (success or error)
    """
    manager = get_parallel_queue_manager()
    start_time = time.time()

    while time.time() - start_time < max_wait_seconds:
        job_status = manager.get_job_status(job_id)

        if not job_status:
            logger.warning(f"Job {job_id} not found in parallel system")
            return False, None

        if job_status.status == JobStatus.COMPLETED:
            logger.info(f"Job {job_id} completed successfully")
            return True, job_status

        elif job_status.status == JobStatus.FAILED:
            logger.error(f"Job {job_id} failed: {job_status.error_message or 'Unknown error'}")
            return True, job_status

        # Still processing, wait a bit
        await asyncio.sleep(POLL_INTERVAL)

    logger.info(f"Timed out waiting for job {job_id} after {max_wait_seconds}s")
    return False, job_status


async def _get_paper_from_parallel_system(identifier: str) -> Optional[Paper]:
    """Get paper from the parallel processing database."""

    db = get_parallel_db()

    with Session(db.engine) as session:
        statement = select(Paper).where(Paper.identifier == identifier)
        paper = session.exec(statement).first()
        return paper


async def _submit_job_to_parallel_system(paper: Paper, identifier: str) -> Optional[str]:
    """Submit a job to the parallel processing system."""
    manager = get_parallel_queue_manager()

    try:
        # No more dict conversion! Pass Paper object directly
        job_id = manager.submit_job(
            entity=paper,  # Paper object, not dict!
            input_path=paper.pdf_path,
            job_type=JobType.FAST_TEXT
        )

        if job_id:
            logger.info(f"Submitted job {job_id} for paper {identifier}")
        else:
            logger.warning(f"Failed to submit job for {identifier} - queue may be full")

        return job_id

    except Exception as e:
        logger.error(f"Failed to submit job to parallel processing: {e}")
        return None


def prefetch_papers_background(papers: List[PaperMetadata], count: int) -> None:
    """Start background prefetching for top N papers."""
    if count <= 0:
        return
    logger = logging.getLogger(__name__)

    try:
        # Get the current event loop
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.warning("No running event loop found for background prefetching")
        return

    # Create and schedule tasks for background execution
    for paper_metadata in papers[:count]:
        # Expect PaperMetadata objects

        logger.debug(f"Creating background task for {paper_metadata.identifier}")

        # Create task that will run in the background
        task = loop.create_task(fetch_paper_async(
            paper_metadata=paper_metadata,
            auto_process=True,
            wait_for_processing=False  # Fire and forget
        ))

        # Add done callback to log completion/errors
        task.add_done_callback(lambda t, identifier=paper_metadata.identifier: _task_done_callback(t, identifier))

    logger.info(f"Queued {count} papers for background download and processing")


def _task_done_callback(task, identifier: str) -> None:
    """Callback for when background task completes."""
    logger = logging.getLogger(__name__)

    try:
        if task.exception():
            logger.error(f"Background fetch failed for {identifier}: {task.exception()}")
        else:
            result = task.result()
            logger.debug(f"Background fetch completed for {identifier}, status: {result.status.value}")
    except Exception as e:
        logger.error(f"Error in background task callback for {identifier}: {e}")


async def batch_check_availability_async(papers: List[PaperMetadata]) -> PaperAvailability:
    """Check availability for multiple papers concurrently."""
    tasks = []
    for paper in papers:
        if paper.identifier:
            # Schedule availability check
            tasks.append(check_paper_availability_async(paper))
        else:
            # No identifier, mark as unavailable (create a completed future)
            future = asyncio.get_event_loop().create_future()
            future.set_result({"available": False, "sources": []})
            tasks.append(future)

    # Wait for all availability checks to complete
    return await asyncio.gather(*tasks, return_exceptions=True)


async def _resolve_identifier_to_metadata(identifier: str) -> Optional[PaperMetadata]:
    """
    Resolve any identifier to PaperMetadata by checking each repo's native format.

    Args:
        identifier: DOI, ArXiv ID, or OpenAlex URL

    Returns:
        PaperMetadata with all available fields populated, or None if not found
    """
    logger = logging.getLogger(__name__)

    # First pass: Check for native identifier matches
    for repo in [available_repository_map[PaperSource.OPENALEX],
                 available_repository_map[PaperSource.ARXIV]]:
        if repo.matches_native_identifier(identifier):
            logger.debug(f"Identifier {identifier} matches {repo.source_name.value} native format")
            try:
                metadata = await repo.get_metadata_async(identifier)
                if metadata:
                    return metadata
            except Exception as e:
                logger.debug(f"Failed to fetch from native repo {repo.source_name.value}: {e}")

    # Second pass: DOI is universal, try all DOI-capable repos
    if PaperRepositoryBase._is_doi(identifier):
        doi_capable_repos = [available_repository_map[PaperSource.OPENALEX]]
        if PaperSource.UNPAYWALL in available_repository_map:
            doi_capable_repos.append(available_repository_map[PaperSource.UNPAYWALL])

        for repo in doi_capable_repos:
            try:
                metadata = await repo.get_metadata_async(identifier)
                if metadata:
                    return metadata
            except Exception as e:
                logger.debug(f"DOI fetch from {repo.source_name.value} failed: {e}")

    logger.warning(f"Could not resolve identifier to metadata: {identifier}")
    return None


async def check_paper_availability_async(
    paper_metadata: PaperMetadata
) -> PaperAvailability:
    """
    Async check if paper can be downloaded without actually downloading.

    Args:
        identifier: DOI, arXiv ID, or OpenAlex ID
        metadata: Optional existing metadata to avoid re-fetching

    Returns:
        Dict with 'available' bool and 'sources' list
    """
    available_sources = []

    # Check each repository
    for source_enum, repo in available_repository_map.items():
        logger.debug(f"Checking availability for {paper_metadata.identifier} from {source_enum.value}")
        # Skip if we already know this source has the PDF
        # (metadata came from here AND has a pdf_url)
        logger.debug(f"Paper metadata source: {paper_metadata.source}, source enum: {source_enum}")
        logger.debug(f"Paper metadata pdf_url: {paper_metadata.pdf_url}")
        if paper_metadata.source == source_enum and paper_metadata.pdf_url:
            available_sources.append(source_enum)
            logger.debug(f"{source_enum.value} PDF already known from metadata")
            continue

        # Determine which identifier to use for this repository
        check_identifier = None

        # First: Try main identifier if repo natively supports it
        if repo.matches_native_identifier(paper_metadata.identifier):
            check_identifier = paper_metadata.identifier

        # Second: Try DOI if available and repo supports DOIs
        elif paper_metadata.doi and repo.matches_native_identifier(paper_metadata.doi):
            check_identifier = paper_metadata.doi

        # Third: Try ArXiv ID for ArXiv repo
        elif paper_metadata.arxiv_id and source_enum == PaperSource.ARXIV:
            check_identifier = paper_metadata.arxiv_id

        # Skip this repo if no compatible identifier
        if not check_identifier:
            logger.debug(f"Skipping {source_enum.value} - no compatible identifier")
            continue

        try:
            # Check if source has PDF using appropriate identifier
            pdf_url = await repo.check_pdf_availability_async(check_identifier, timeout=10)
            if pdf_url:
                available_sources.append(source_enum)
                logger.debug(f"{source_enum.value} PDF available for {check_identifier}")
        except Exception as e:
            logger.debug(f"{source_enum.value} availability check failed: {e}")
            continue

    return PaperAvailability(
        identifier=paper_metadata.identifier,
        available=len(available_sources) > 0,
        sources=available_sources
    )

async def _get_or_create_paper(identifier: str, metadata: PaperMetadata = None) -> Paper:
    """Get existing paper or create new one - parallel processing focused."""

    # First try to get from parallel processing system
    paper = await _get_paper_from_parallel_system(identifier)

    # If we got a real paper, return it
    if paper and paper.status != PaperStatus.DOI_NOT_FOUND:
        return paper

    # Create new paper with metadata if provided
    if metadata:
        # Convert metadata to Paper object
        authors = []
        if metadata.authors:
            for author_data in metadata.authors:
                if isinstance(author_data, dict):
                    # Keep as dict for JSON serialization
                    authors.append({
                        "name": author_data.get("name", ""),
                        "affiliation": author_data.get("affiliation")
                    })
                else:
                    # Convert string to dict
                    authors.append({"name": str(author_data)})

        paper = Paper(
            identifier=identifier,
            # Typed identifiers are carried through verbatim - each scheme stays in
            # its own field, never coalesced into another. identifier is the master.
            doi=metadata.doi,
            arxiv_id=metadata.arxiv_id,
            openalex_id=metadata.openalex_id,
            title=metadata.title,
            authors=authors,
            abstract=metadata.abstract,
            year=metadata.year,
            citations_count=metadata.citation_count if metadata.citation_count is not None else 0,
            pdf_url=metadata.pdf_url,
            raw_metadata=metadata.raw_metadata,
            source=metadata.source,
            status=PaperStatus.METADATA_AVAILABLE  # We have metadata but no PDF yet
        )
    else:
        # Create minimal paper object
        paper = Paper(identifier=identifier, status=PaperStatus.DOI_NOT_FOUND)

    return paper


async def _download_pdf_from_sources(paper: Paper, availability: PaperAvailability) -> Paper:
    """Download PDF from available sources in priority order."""

    for available_source in availability.sources:
        logger.info(f"Trying source: {available_source} for {paper.identifier}")

        repo = available_repository_map.get(available_source)
        if not repo:
            logger.warning(f"Unknown source: {available_source}")
            continue

        try:
            # Let each repository handle its own download logic
            result = await repo.download_pdf_async(paper.identifier)

            if result.success and result.local_path:
                paper.pdf_path = result.local_path
                paper.source = available_source  # available_source is already PaperSource enum
                paper.status = PaperStatus.PDF_DOWNLOADED
                logger.info(f"Successfully downloaded from {available_source}: {result.local_path}")
                return paper

        except Exception as e:
            logger.debug(f"{available_source} download failed: {e}")
            continue

    # No sources worked
    logger.warning(f"Failed to download from all sources for {paper.identifier}")
    paper.status = PaperStatus.NO_PDF_ACCESS
    return paper


async def fetch_paper_async(
    paper_metadata: PaperMetadata,
    availability: PaperAvailability = None,
    auto_process: bool = True,
    wait_for_processing: bool = False,
    max_wait_seconds: float = MAX_WAIT_TIME,
) -> Paper:
    """
    Fetch paper with rich metadata (use after search).

    This version uses the parallel processing system as the primary interface,
    with jobs as the main entity and papers as subordinate.

    Args:
        paper_metadata: Full metadata with identifier, source, DOI, etc.
        availability: Optional pre-checked availability to avoid re-checking
        auto_process: Submit to processing queue if PDF is found
        wait_for_processing: Wait for small files to complete processing
        max_wait_seconds: Maximum time to wait for processing

    Returns:
        Paper object with all available data
    """
    identifier = paper_metadata.identifier
    # Ensure parallel processing system is started
    manager = get_parallel_queue_manager()
    if not manager.is_running:
        logger.info("Starting parallel processing system")
        manager.start()

    # 1. Check if there's already an active job for this identifier
    existing_jobs = manager.get_entity_jobs(identifier)
    active_job = None

    for job in existing_jobs:
        if job and job.status in [JobStatus.QUEUED, JobStatus.PROCESSING]:
            active_job = job
            break
        elif job and job.status == JobStatus.COMPLETED:
            # Job completed, get the paper from parallel processing database
            logger.info(f"Found completed job for {identifier}")
            return await _get_paper_from_parallel_system(identifier)

    # 2. If we have an active job and caller wants to wait, wait for it
    if active_job and wait_for_processing:
        logger.info(f"Waiting for existing job {active_job.job_id} for {identifier}")
        completed, job_status = await _wait_for_processing_parallel(
            active_job.job_id, max_wait_seconds
        )
        if completed and job_status and job_status.status == JobStatus.COMPLETED:
            return await _get_paper_from_parallel_system(identifier)

    # 3. If we have an active job but not waiting, return current paper state
    if active_job:
        return await _get_paper_from_parallel_system(identifier)

    # 4. No active job - we need to get/create paper and potentially submit new job
    paper = await _get_or_create_paper(identifier, paper_metadata)

    # 5. Check availability and download PDF (if not already done)
    if not paper.pdf_path:
        availability = await check_paper_availability_async(paper_metadata)
        logger.debug(f"Availability check for {identifier}: {availability.available}")

        if not availability.available:
            logger.info(f"Paper {identifier} not available for download, setting NO_PDF_ACCESS status")
            paper.status = PaperStatus.NO_PDF_ACCESS
            return paper

        # Download PDF from available sources
        logger.debug(f"Starting PDF download for {identifier}")
        paper = await _download_pdf_from_sources(paper, availability)

    # Cache attributes that we'll need after database commit (which expires attributes)
    pdf_path_cache = paper.pdf_path

    # 6. Submit to parallel processing if we have a PDF and auto_process is enabled
    if auto_process and pdf_path_cache:
        job_id = await _submit_job_to_parallel_system(paper, identifier)

        if job_id and wait_for_processing:
            # Wait for the job if requested
            # Calculate file size in MB
            if not pdf_path_cache or not os.path.exists(pdf_path_cache):
                size_mb = 0
            else:
                size_mb = os.path.getsize(pdf_path_cache) / (1024 * 1024)

            if size_mb <= SMALL_FILE_THRESHOLD_MB:
                logger.info(f"Small PDF ({size_mb:.1f}MB), waiting up to {max_wait_seconds}s for processing")
                completed, job_status = await _wait_for_processing_parallel(job_id, max_wait_seconds)

                if completed and job_status and job_status.status == JobStatus.COMPLETED:
                    updated_paper = await _get_paper_from_parallel_system(identifier)
                    return updated_paper or paper

    # Return paper from parallel system if processing was attempted, otherwise return local paper
    final_paper = await _get_paper_from_parallel_system(identifier) or paper

    # Ensure we always return a Paper object, even if something went wrong
    if final_paper is None:
        final_paper = Paper(identifier=identifier, status=PaperStatus.ERROR)
        logger.error(f"Failed to create/retrieve paper for {identifier}, returning error paper")

    return final_paper


async def fetch_paper_by_identifier_async(
    identifier: str,
    auto_process: bool = True,
    wait_for_processing: bool = False,
    max_wait_seconds: float = MAX_WAIT_TIME,
) -> Paper:
    """
    Fetch paper by identifier string (DOI, ArXiv ID, or OpenAlex URL).

    This is a convenience wrapper that resolves identifier → metadata first.
    Use this for MCP endpoints and direct user calls with string identifiers.

    Args:
        identifier: DOI, ArXiv ID, or OpenAlex URL
        auto_process: Submit to processing queue if PDF is found
        wait_for_processing: Wait for small files to complete processing
        max_wait_seconds: Maximum time to wait for processing

    Returns:
        Paper object
    """
    # Resolve identifier to metadata
    paper_metadata = await _resolve_identifier_to_metadata(identifier)

    if not paper_metadata:
        logger.warning(f"Could not resolve identifier to metadata: {identifier}")
        return Paper(identifier=identifier, status=PaperStatus.DOI_NOT_FOUND)

    # Use core function with rich metadata
    return await fetch_paper_async(
        paper_metadata=paper_metadata,
        auto_process=auto_process,
        wait_for_processing=wait_for_processing,
        max_wait_seconds=max_wait_seconds
    )
