"""Data models and exception definitions for the CleverCrest Document Extraction Engine (Module 11)."""

from dataclasses import dataclass, field
from typing import Any


class ExtractionError(Exception):
    """Base exception for all document extraction errors."""

    def __init__(self, message: str, error_code: str = "ERR_EXTRACTION_FAILED"):
        super().__init__(message)
        self.message = message
        self.error_code = error_code


class UnsupportedFileTypeError(ExtractionError):
    """Raised when an uploaded document file type is unsupported or unrecognized."""

    def __init__(self, message: str = "Unsupported file type for extraction."):
        super().__init__(message, error_code="ERR_UNSUPPORTED_FILE_TYPE")


class CorruptedFileError(ExtractionError):
    """Raised when a document cannot be parsed or read due to corruption or malformed bytes."""

    def __init__(self, message: str = "Document is malformed or corrupted."):
        super().__init__(message, error_code="ERR_CORRUPTED_FILE")


class PasswordProtectedFileError(ExtractionError):
    """Raised when a document is encrypted or password-protected and cannot be decrypted."""

    def __init__(self, message: str = "Document is encrypted or password-protected."):
        super().__init__(message, error_code="ERR_PASSWORD_PROTECTED")


class EmptyDocumentError(ExtractionError):
    """Raised when a document contains zero extractable text or content."""

    def __init__(self, message: str = "Document contains no extractable text."):
        super().__init__(message, error_code="ERR_EMPTY_DOCUMENT")


class OcrUnavailableError(ExtractionError):
    """Raised when an image/scanned document requires OCR but local Tesseract OCR binary is missing or disabled."""

    def __init__(self, message: str = "Local OCR engine is unavailable: Tesseract binary not found or OCR disabled."):
        super().__init__(message, error_code="ERR_OCR_UNAVAILABLE")


class OcrExecutionError(ExtractionError):
    """Raised when local Tesseract OCR execution fails, crashes, or times out."""

    def __init__(self, message: str = "OCR execution failed during text recognition."):
        super().__init__(message, error_code="ERR_OCR_EXECUTION_FAILED")


@dataclass
class ExtractionSection:
    """A structurally-grounded block or section extracted from a source document."""

    content: str
    page_number: int | None = None
    slide_number: int | None = None
    sheet_name: str | None = None
    row_start: int | None = None
    row_end: int | None = None
    heading_hierarchy: list[str] = field(default_factory=list)
    ocr_applied: bool = False
    section_type: str = "text"  # text, table, title, header, etc.

    def to_provenance(self, source_type: str) -> dict[str, Any]:
        """Convert section positional boundaries to a JSON-serializable provenance dict."""
        return {
            "source_type": source_type,
            "page_start": self.page_number,
            "page_end": self.page_number,
            "slide_number": self.slide_number,
            "sheet_name": self.sheet_name,
            "row_start": self.row_start,
            "row_end": self.row_end,
            "heading_hierarchy": list(self.heading_hierarchy or []),
            "ocr_applied": self.ocr_applied,
            "section_type": self.section_type,
        }


@dataclass
class ExtractionResult:
    """Complete extraction payload containing full text, structural sections, and file metadata."""

    text: str
    sections: list[ExtractionSection] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    source_type: str = "unknown"

    @property
    def char_count(self) -> int:
        return len(self.text)

    @property
    def word_count(self) -> int:
        return len(self.text.split())
