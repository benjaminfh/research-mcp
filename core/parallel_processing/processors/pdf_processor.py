"""
PDF processor implementation using generic entity management.

Uses EntityProcessor base class for automatic entity management, dramatically
reducing boilerplate code while maintaining full functionality.
"""

import os
import re
import json
from typing import Dict, Any, Type, Optional
import logging
from pydantic import BaseModel
from pathlib import Path
from datetime import datetime
from sqlmodel import Session, select
from io import BytesIO
from difflib import SequenceMatcher

from docling.document_converter import DocumentConverter
from docling.datamodel.base_models import InputFormat, DocumentStream
from docling.document_converter import PdfFormatOption
from docling.datamodel.pipeline_options import PdfPipelineOptions, TableFormerMode

from core.models.paper import Paper

from .entity_processor import EntityProcessor
from .docling_singleton import docling_service
from .processing_config import ProcessingConfig
from core.models.job import ProcessingJob
from ..processing_results.models import ProcessingResult
from core.models.enums import PaperStatus
from core.models.paper import ProcessedVersion, PaperProcessingDiagnostics
from ..job_management.db_accessor import SystemDiagnostics

import sys
sys.path.append(str(Path(__file__).parent.parent.parent.parent))
from tools.common_security import (
    DOWNLOAD_DIR,
    ALLOWED_EXTENSIONS,
    BLOCKED_EXTENSIONS,
    is_safe_extension,
    get_safe_download_path
)

logger = logging.getLogger(__name__)


# ==============================================================================
# PDFProcessor Class (consolidated all PDF processing methods)
# ==============================================================================

class PDFProcessor(EntityProcessor):
    """
    PDF processor using automatic entity management.

    Only needs to implement the core processing logic and model definition.
    All database operations are handled automatically.
    """

    def __init__(self, config: ProcessingConfig):
        """Initialize with processing configuration."""
        self.config = config
        super().__init__()  # Sets up automatic entity database

    def get_entity_model(self) -> Type[BaseModel]:
        """Return Paper model."""
        return Paper

    def get_processor_name(self) -> str:
        """Get canonical processor name based on configuration."""
        return "rich" if self.config.formula_enrichment else "fast"

    def process(self, job: ProcessingJob) -> ProcessingResult:
        """Process PDF job with automatic entity context."""
        logger.info(f"PDFProcessor processing job {job.job_id} for entity {job.entity_id}")

        start_time = datetime.now()

        try:
            # Process PDF using integrated method
            raw_result = self._process_pdf(
                filepath=job.input_path,
                extract_tables=self.config.extract_tables,
                extract_figures=self.config.extract_figures,
                ocr_enabled=self.config.ocr_enabled,
                formula_enrichment=self.config.formula_enrichment,
                table_mode=self.config.table_mode,
                output_format=self.config.output_format,
                save_output=self.config.save_output
            )

            # Automatic title verification using entity data (disabled for now)
            # raw_result = self._perform_title_verification(job, raw_result)

            processing_time = (datetime.now() - start_time).total_seconds()

            # Create structured result
            system_diagnostics = SystemDiagnostics(
                processing_time=processing_time,
                error=raw_result.get("error")
            )

            paper_diagnostics = PaperProcessingDiagnostics(
                title_match_score=raw_result.get("title_match_score"),
                title_verification_failed=raw_result.get("title_verification_failed"),
                extracted_title=raw_result.get("extracted_title")
            )

            return ProcessingResult(
                status=raw_result.get("status", "success"),
                error=raw_result.get("error"),
                processing_time=processing_time,
                system_diagnostics=system_diagnostics,
                entity_diagnostics=paper_diagnostics,
                result_data={
                    "output_dir": raw_result.get("output_dir"),
                    "markdown_file": raw_result.get("markdown_file"),
                    "markdown": raw_result.get("markdown"),
                    "extracted_title": raw_result.get("extracted_title")
                }
            )

        except Exception as e:
            processing_time = (datetime.now() - start_time).total_seconds()
            error_msg = f"PDFProcessor error: {str(e)}"
            logger.error(f"PDFProcessor failed for job {job.job_id}: {error_msg}")

            system_diagnostics = SystemDiagnostics(
                processing_time=processing_time,
                error=error_msg
            )

            return ProcessingResult(
                status="error",
                error=error_msg,
                processing_time=processing_time,
                system_diagnostics=system_diagnostics,
                entity_diagnostics=None,
                result_data={}
            )

    def get_lock_key(self, job: ProcessingJob) -> str:
        """Entity-level locking for PDFs."""
        return job.entity_id



    def validate_result(self, result: ProcessingResult) -> bool:
        """Check if processing result is valid."""
        if result.is_error:
            return False
        if not result.result_data.get("output_dir") or not result.result_data.get("markdown_file"):
            return False
        return True

    # ==============================================================================
    # PDF Processing Methods (consolidated from standalone functions)
    # ==============================================================================

    def _process_pdf(
        self,
        filepath: str,
        extract_tables: bool = True,
        extract_figures: bool = False,
        ocr_enabled: bool = False,
        formula_enrichment: bool = False,
        table_mode: str = "fast",
        output_format: str = "markdown",
        save_output: bool = True
    ) -> Dict[str, Any]:
        """
        Process a PDF file using Docling to extract content, tables, and structure.

        Args:
            filepath: Path to the PDF file
            extract_tables: Extract and structure tables
            extract_figures: Extract figures/images
            ocr_enabled: Enable OCR for scanned documents
            table_mode: Table extraction mode ('fast' or 'accurate')
            output_format: Output format ('markdown', 'json', 'text')
            save_output: Save output to file instead of returning content

        Returns:
            Dictionary with metadata and file paths (not content)
        """
        file_path = Path(filepath)

        if not file_path.exists():
            raise FileNotFoundError(f"File {filepath} not found")

        if file_path.suffix.lower() != '.pdf':
            raise ValueError(f"File must be a PDF, got {file_path.suffix}")

        try:
            # Get converter from singleton service (cached by configuration)
            converter = docling_service.get_converter(
                ocr_enabled=ocr_enabled,
                formula_enrichment=formula_enrichment,
                table_mode=table_mode if extract_tables else "fast"
            )

            # Convert the document
            logger.info(f"Processing PDF: {file_path}")
            result = converter.convert(str(file_path))

            if result.status.value != "success":
                return {
                    "status": "error",
                    "error": f"Conversion failed with status: {result.status.value}",
                    "filepath": str(file_path)
                }

            doc = result.document

            # Create output directory with mode-specific subdirectory
            mode = "rich" if formula_enrichment else "fast"
            output_dir = DOWNLOAD_DIR / "processed" / file_path.stem / mode
            output_dir.mkdir(parents=True, exist_ok=True)

            # Export content based on requested format
            if output_format == "markdown":
                content = doc.export_to_markdown()
                ext = ".md"
            elif output_format == "text":
                content = doc.export_to_text()
                ext = ".txt"
            elif output_format == "json":
                content = doc.export_to_dict()
                ext = ".json"
            else:
                content = doc.export_to_markdown()
                ext = ".md"

            # Clean up content for text/markdown formats
            if isinstance(content, str) and ext in [".md", ".txt"]:
                # Remove standalone page numbers (lines with only digits)
                content = re.sub(r'^\d+$', '', content, flags=re.MULTILINE)
                # Replace multiple newlines with single newline
                content = re.sub(r'\n{3,}', '\n\n', content)

            # Save main content to file
            output_file = output_dir / f"{file_path.stem}_processed{ext}"
            if save_output:
                if ext == ".json":
                    output_file.write_text(json.dumps(content, indent=2))
                else:
                    output_file.write_text(content)
                logger.info(f"Saved processed content to: {output_file}")

            # Prepare response with metadata and content
            response = {
                "status": "success",
                "source_file": str(file_path),
                "markdown_file_name": output_file.name if save_output else None,
                "output_dir_path": str(output_dir) if save_output else None,
                "output_format": output_format,
                "markdown": content if output_format == "markdown" and isinstance(content, str) else None,
                "metadata": {
                    "page_count": len(doc.pages) if doc.pages else 0,
                    "title": doc.title if hasattr(doc, 'title') else None,
                    "content_length": len(content) if isinstance(content, str) else None,
                    "table_count": len(doc.tables) if hasattr(doc, 'tables') else 0,
                    "figure_count": len(doc.figures) if hasattr(doc, 'figures') else 0,
                }
            }

            # Extract and save tables if requested
            if extract_tables and hasattr(doc, 'tables') and doc.tables:
                tables_dir = output_dir / "tables"
                tables_dir.mkdir(exist_ok=True)

                table_files = []
                for idx, table in enumerate(doc.tables):
                    table_file = tables_dir / f"table_{idx+1}.md"
                    table_content = table.export_to_markdown() if hasattr(table, 'export_to_markdown') else str(table)

                    if save_output:
                        table_file.write_text(table_content)
                        table_files.append(str(table_file))

                response["table_files"] = table_files if save_output else []
                response["metadata"]["tables_extracted"] = True

            # Extract figures if requested
            if extract_figures and hasattr(doc, 'figures') and doc.figures:
                figures_dir = output_dir / "figures"
                figures_dir.mkdir(exist_ok=True)

                figure_files = []
                for idx, figure in enumerate(doc.figures):
                    if hasattr(figure, 'image'):
                        figure_path = figures_dir / f"figure_{idx+1}.png"

                        if hasattr(figure.image, 'save'):
                            figure.image.save(str(figure_path))
                            figure_files.append({
                                "path": str(figure_path),
                                "caption": figure.caption if hasattr(figure, 'caption') else None
                            })

                response["figure_files"] = figure_files
                response["metadata"]["figures_extracted"] = True

            return response

        except Exception as e:
            return {
                "status": "error",
                "error": str(e),
                "filepath": str(file_path)
            }

    def _extract_title_from_markdown(self, markdown_content: str) -> Optional[str]:
        """Extract the first heading from markdown content."""
        if not markdown_content or not markdown_content.strip():
            return None

        lines = markdown_content.split('\n')

        # Look for first # heading (main title)
        for line in lines:
            line = line.strip()
            if line.startswith('# ') and len(line) > 2:
                title = line[2:].strip().rstrip('#').strip()
                if title:
                    return title

        # Fallback: look for any heading level
        for line in lines:
            line = line.strip()
            if line.startswith('#') and ' ' in line:
                title = re.sub(r'^#+\s*', '', line).rstrip('#').strip()
                if title and len(title) > 10:
                    return title

        return None

    def _clean_title_for_comparison(self, title: str) -> str:
        """Normalize title for fuzzy comparison."""
        if not title:
            return ""
        title = title.lower()
        title = re.sub(r'[^\w\s]', ' ', title)
        title = re.sub(r'\s+', ' ', title).strip()
        return title

    def _calculate_title_similarity(self, title1: str, title2: str) -> Optional[float]:
        """Calculate similarity score between two titles."""
        if not title1 or not title2:
            return None

        clean1 = self._clean_title_for_comparison(title1)
        clean2 = self._clean_title_for_comparison(title2)

        if not clean1 or not clean2:
            return None

        if len(clean1.split()) < 2 or len(clean2.split()) < 2:
            return None

        sequence_ratio = SequenceMatcher(None, clean1, clean2).ratio()

        tokens1 = set(clean1.split())
        tokens2 = set(clean2.split())

        if not tokens1 and not tokens2:
            token_overlap = 1.0
        elif not tokens1 or not tokens2:
            token_overlap = 0.0
        else:
            intersection = tokens1.intersection(tokens2)
            union = tokens1.union(tokens2)
            token_overlap = len(intersection) / len(union) if union else 0.0

        combined_score = (0.5 * token_overlap + 0.3 * sequence_ratio)
        return min(1.0, combined_score)

    # Custom entity management (overrides defaults)

    def _apply_processing_results(self, entity: Paper, result: ProcessingResult) -> Dict[str, Any]:
        """Apply PDF processing results to Paper."""
        entity_dict = entity.model_dump()

        if result.is_success:
            entity_dict["status"] = PaperStatus.COMPLETED.value

            # Use centralized processor name
            processor_name = self.get_processor_name()

            # Build markdown path from result data
            output_dir = result.result_data.get("output_dir", "")
            markdown_file = result.result_data.get("markdown_file", "")
            markdown_path = f"{output_dir}/{markdown_file}" if output_dir and markdown_file else None

            # Create version entry with path included
            new_version = ProcessedVersion(
                processor_name=processor_name,
                content=result.result_data.get("markdown"),
                markdown_path=markdown_path,
                timestamp=datetime.now()
            )

            # Append to existing versions or create new list
            if entity_dict.get("processed_content"):
                # Remove existing version with same processor name to avoid duplicates
                existing_versions = [
                    v for v in entity_dict["processed_content"]
                    if (isinstance(v, ProcessedVersion) and v.processor_name != processor_name) or
                       (isinstance(v, dict) and v.get("processor_name") != processor_name)
                ]
                existing_versions.append(new_version)
                entity_dict["processed_content"] = existing_versions
            else:
                entity_dict["processed_content"] = [new_version]
        else:
            entity_dict["status"] = PaperStatus.ERROR.value

        return entity_dict

    def _can_fetch_entity(self, entity) -> bool:
        """Check if Paper is ready to fetch."""
        if not entity:
            return False
        return (entity.status == PaperStatus.COMPLETED.value and
                entity.processed_content is not None)

    def _perform_title_verification(self, job: ProcessingJob, result: Dict[str, Any]) -> Dict[str, Any]:
        """Perform title verification using Paper context (automatic entity access)."""
        # Get Paper entity using SQLModel Session
        paper = None
        with Session(self.db.engine) as session:
            statement = select(Paper).where(Paper.identifier == job.entity_id)
            paper = session.exec(statement).first()
        expected_title = paper.title if paper else None

        if not expected_title:
            return result

        # Extract title from markdown
        markdown_content = result.get("markdown", "")
        extracted_title = self._extract_title_from_markdown(markdown_content)

        if not extracted_title:
            return result

        try:
            # Calculate similarity using inline helpers
            similarity_score = self._calculate_title_similarity(expected_title, extracted_title)

            if similarity_score is None:
                return result

            is_match = similarity_score >= 0.7

            result["title_match_score"] = similarity_score
            result["title_verification_failed"] = not is_match
            result["expected_title"] = expected_title
            result["extracted_title"] = extracted_title

            if not is_match:
                result["status"] = "error"
                result["error"] = f"Title verification failed: expected '{expected_title}', got '{extracted_title}' (score: {similarity_score:.3f})"

        except Exception as e:
            logger.warning(f"Title verification error for {job.job_id}: {e}")

        return result


