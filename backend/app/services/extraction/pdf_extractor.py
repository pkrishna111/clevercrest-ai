"""PDF Document Extractor for CleverCrest AI (Module 11).

Extracts page-by-page text, detects password protection, traps malformed PDFs,
and provides hybrid fallback to local Tesseract OCR for scanned or image-only pages.
"""

import io
import logging
from typing import Any

import pypdf
from pypdf.errors import FileNotDecryptedError, PdfReadError

from app.services.extraction.models import (
    CorruptedFileError,
    EmptyDocumentError,
    ExtractionResult,
    ExtractionSection,
    PasswordProtectedFileError,
)
from app.services.extraction.ocr_service import get_ocr_service

logger = logging.getLogger(__name__)

MAX_PDF_PAGES = 1000


class PdfExtractor:
    """Extracts text and page structure from PDF documents with hybrid OCR fallback."""

    def __init__(self, enable_ocr_fallback: bool = True):
        self.enable_ocr_fallback = enable_ocr_fallback

    def extract(self, content: bytes, filename: str = "document.pdf") -> ExtractionResult:
        """Extract text and structural sections from raw PDF bytes."""
        if not content:
            raise EmptyDocumentError(f"PDF file '{filename}' is empty.")

        try:
            reader = pypdf.PdfReader(io.BytesIO(content))
        except PdfReadError as exc:
            raise CorruptedFileError(f"Corrupted or invalid PDF file '{filename}': {exc}") from exc
        except Exception as exc:
            raise CorruptedFileError(f"Failed to parse PDF file '{filename}': {exc}") from exc

        # Check for password protection / encryption
        if reader.is_encrypted:
            try:
                # Attempt to decrypt with default/empty password
                decrypt_success = reader.decrypt("")
                if decrypt_success == 0:
                    raise PasswordProtectedFileError(f"PDF file '{filename}' is password-protected.")
            except (FileNotDecryptedError, PasswordProtectedFileError):
                raise PasswordProtectedFileError(f"PDF file '{filename}' is password-protected.")
            except Exception as exc:
                raise PasswordProtectedFileError(f"PDF file '{filename}' is password-protected: {exc}") from exc

        total_pages = len(reader.pages)
        if total_pages == 0:
            raise EmptyDocumentError(f"PDF file '{filename}' has 0 pages.")
        if total_pages > MAX_PDF_PAGES:
            raise CorruptedFileError(
                f"PDF file '{filename}' exceeds maximum allowable page limit of {MAX_PDF_PAGES} (found {total_pages})."
            )

        sections: list[ExtractionSection] = []
        ocr_service = get_ocr_service()
        ocr_used_in_doc = False

        for page_idx, page in enumerate(reader.pages):
            page_num = page_idx + 1
            page_text = ""
            page_ocr_applied = False

            try:
                page_text = page.extract_text() or ""
            except Exception as exc:
                logger.warning("Failed standard text extraction on page %d of %s: %s", page_num, filename, exc)

            clean_page_text = page_text.strip()

            # Hybrid OCR fallback: if native text is absent/scanty and OCR is available, try image extraction
            if (not clean_page_text or len(clean_page_text) < 15) and self.enable_ocr_fallback and ocr_service.is_available():
                ocr_page_text_parts: list[str] = []
                try:
                    for img in getattr(page, "images", []):
                        try:
                            img_text = ocr_service.extract_text_from_image(img.data)
                            if img_text.strip():
                                ocr_page_text_parts.append(img_text.strip())
                        except Exception as ocr_err:
                            logger.debug("Page image OCR skipped/failed: %s", ocr_err)
                except Exception as img_err:
                    logger.debug("Failed extracting page images for OCR on page %d: %s", page_num, img_err)

                if ocr_page_text_parts:
                    clean_page_text = "\n\n".join(ocr_page_text_parts)
                    page_ocr_applied = True
                    ocr_used_in_doc = True

            if clean_page_text:
                sections.append(
                    ExtractionSection(
                        content=clean_page_text,
                        page_number=page_num,
                        heading_hierarchy=[],
                        ocr_applied=page_ocr_applied,
                        section_type="page",
                    )
                )

        full_text = "\n\n".join(s.content for s in sections).strip()
        if not full_text:
            raise EmptyDocumentError(f"PDF file '{filename}' contains no extractable text.")

        metadata: dict[str, Any] = {
            "total_pages": total_pages,
            "extracted_pages": len(sections),
            "ocr_used": ocr_used_in_doc,
        }
        if reader.metadata:
            if reader.metadata.title:
                metadata["title"] = reader.metadata.title
            if reader.metadata.author:
                metadata["author"] = reader.metadata.author

        return ExtractionResult(
            text=full_text,
            sections=sections,
            metadata=metadata,
            source_type="pdf",
        )
