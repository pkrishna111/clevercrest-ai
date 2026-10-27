"""CleverCrest Document Extraction Engine (Module 11)."""

from app.services.extraction.docx_extractor import DocxExtractor
from app.services.extraction.extractor_factory import ExtractorFactory
from app.services.extraction.image_extractor import ImageExtractor
from app.services.extraction.models import (
    CorruptedFileError,
    EmptyDocumentError,
    ExtractionError,
    ExtractionResult,
    ExtractionSection,
    OcrExecutionError,
    OcrUnavailableError,
    PasswordProtectedFileError,
    UnsupportedFileTypeError,
)
from app.services.extraction.ocr_service import (
    OcrService,
    get_ocr_service,
    override_ocr_service,
)
from app.services.extraction.pdf_extractor import PdfExtractor
from app.services.extraction.pptx_extractor import PptxExtractor
from app.services.extraction.txt_extractor import TxtExtractor
from app.services.extraction.xlsx_extractor import XlsxExtractor

__all__ = [
    "CorruptedFileError",
    "DocxExtractor",
    "EmptyDocumentError",
    "ExtractionError",
    "ExtractionResult",
    "ExtractionSection",
    "ExtractorFactory",
    "ImageExtractor",
    "OcrExecutionError",
    "OcrService",
    "OcrUnavailableError",
    "PasswordProtectedFileError",
    "PdfExtractor",
    "PptxExtractor",
    "TxtExtractor",
    "UnsupportedFileTypeError",
    "XlsxExtractor",
    "get_ocr_service",
    "override_ocr_service",
]
