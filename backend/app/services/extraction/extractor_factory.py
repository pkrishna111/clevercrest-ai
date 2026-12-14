"""Extractor Factory for CleverCrest AI (Module 11).

Dispatches documents to the appropriate specialized extractor based on file extension,
declared file type, or MIME type.
"""

from pathlib import Path
from typing import Any

from app.services.extraction.docx_extractor import DocxExtractor
from app.services.extraction.image_extractor import ImageExtractor
from app.services.extraction.models import UnsupportedFileTypeError
from app.services.extraction.pdf_extractor import PdfExtractor
from app.services.extraction.pptx_extractor import PptxExtractor
from app.services.extraction.txt_extractor import TxtExtractor
from app.services.extraction.xlsx_extractor import XlsxExtractor


class ExtractorFactory:
    """Factory creating and resolving extractor instances by document format."""

    _pdf_extractor = PdfExtractor()
    _docx_extractor = DocxExtractor()
    _pptx_extractor = PptxExtractor()
    _xlsx_extractor = XlsxExtractor()
    _txt_extractor = TxtExtractor()
    _image_extractor = ImageExtractor()

    @classmethod
    def get_extractor(
        cls,
        filename: str | None = None,
        file_type: str | None = None,
        mime_type: str | None = None,
    ) -> Any:
        """Resolve the appropriate extractor instance for the given document format."""
        # 1. Normalize clues
        ext = Path(filename).suffix.lower() if filename else ""
        ft = (file_type or "").lower().strip()
        mt = (mime_type or "").lower().strip()

        # PDF
        if ext == ".pdf" or ft == "pdf" or "application/pdf" in mt:
            return cls._pdf_extractor

        # DOCX
        if ext == ".docx" or ft == "docx" or "wordprocessingml" in mt:
            return cls._docx_extractor

        # PPTX
        if ext == ".pptx" or ft == "pptx" or "presentationml" in mt:
            return cls._pptx_extractor

        # XLSX / Spreadsheet
        if ext in (".xlsx", ".xls") or ft in ("xlsx", "spreadsheet") or "spreadsheetml" in mt or "ms-excel" in mt:
            return cls._xlsx_extractor

        # TXT
        if ext == ".txt" or ft == "txt" or mt.startswith("text/plain"):
            return cls._txt_extractor

        # Images
        if (
            ext in (".png", ".jpg", ".jpeg", ".webp", ".gif")
            or ft in ("png", "jpg", "jpeg", "image")
            or mt.startswith("image/")
        ):
            return cls._image_extractor

        raise UnsupportedFileTypeError(
            f"No extractor available for file '{filename or 'unknown'}' (type='{file_type}', mime='{mime_type}')."
        )
