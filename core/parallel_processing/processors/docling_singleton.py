"""Singleton pattern for Docling to avoid repeated initialization."""

from docling.document_converter import DocumentConverter
from docling.datamodel.base_models import InputFormat
from docling.document_converter import PdfFormatOption
from docling.datamodel.pipeline_options import PdfPipelineOptions, TableFormerMode
import logging
import torch
import platform

logger = logging.getLogger(__name__)


def detect_hardware():
    """
    Detect available hardware acceleration for Docling.
    Returns: 'cuda', 'mps', or 'cpu'
    """
    if torch.cuda.is_available():
        device = "cuda"
        logger.info(f"CUDA available - using GPU acceleration ({torch.cuda.get_device_name(0)})")
    elif platform.system() == "Darwin" and torch.backends.mps.is_available():
        device = "mps"
        logger.info("MPS (Metal Performance Shaders) available - using Apple Silicon GPU acceleration")
    else:
        device = "cpu"
        logger.info("No GPU acceleration available - using CPU")

    return device


class DoclingService:
    """Singleton service for Docling document converter."""

    _instance = None
    _converters = {}

    def __new__(cls):
        if cls._instance is None:
            logger.info("Initializing Docling service singleton...")
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
            cls._instance._device = detect_hardware()
        return cls._instance

    def _get_converter_key(self, ocr: bool, formula: bool, table_mode: str) -> str:
        """Generate a unique key for converter configuration."""
        return f"ocr_{ocr}_formula_{formula}_table_{table_mode}"

    def get_converter(self, ocr_enabled: bool = False, formula_enrichment: bool = False, table_mode: str = "fast") -> DocumentConverter:
        """
        Get or create a DocumentConverter with specified settings.
        Converters are cached by their configuration.
        """
        key = self._get_converter_key(ocr_enabled, formula_enrichment, table_mode)

        if key not in self._converters:
            logger.info(f"Creating new converter: OCR={ocr_enabled}, formula={formula_enrichment}, table_mode={table_mode}, device={self._device}")

            # Configure pipeline options
            pipeline_options = PdfPipelineOptions()
            pipeline_options.do_ocr = ocr_enabled
            pipeline_options.do_formula_enrichment = formula_enrichment
            pipeline_options.do_table_structure = True

            if table_mode == "accurate":
                pipeline_options.table_structure_options.mode = TableFormerMode.ACCURATE
            else:
                pipeline_options.table_structure_options.mode = TableFormerMode.FAST

            # Note: Device configuration is typically automatic in Docling
            # It will use available hardware acceleration automatically
            # Log the device being used for awareness

            # Create and cache the converter
            self._converters[key] = DocumentConverter(
                format_options={
                    InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)
                }
            )

            logger.info(f"Converter created and cached with key: {key} on device: {self._device}")

        return self._converters[key]

    def get_generic_converter(self) -> DocumentConverter:
        """Get a generic converter for non-PDF documents."""
        key = "generic"

        if key not in self._converters:
            logger.info("Creating generic document converter")
            self._converters[key] = DocumentConverter()

        return self._converters[key]

    def initialize_common_converters(self):
        """Pre-initialize commonly used converters to avoid startup delay."""
        if not self._initialized:
            logger.info("Pre-initializing common Docling converters...")

            # Initialize the most common configurations
            self.get_converter(ocr_enabled=False, formula_enrichment=False, table_mode="fast")  # Default fast mode
            self.get_generic_converter()  # Generic converter for other formats

            self._initialized = True
            logger.info("Docling service initialization complete")


# Global singleton instance
docling_service = DoclingService()