"""Plain Text (TXT) Document Extractor for CleverCrest AI (Module 11).

Extracts and structures plain text files with robust multi-encoding detection
(UTF-8, UTF-8-SIG, Windows-1252, ISO-8859-1), line ending normalization,
and paragraph structure detection.
"""

import logging
from typing import Any

from app.services.extraction.models import (
    CorruptedFileError,
    EmptyDocumentError,
    ExtractionResult,
    ExtractionSection,
)

logger = logging.getLogger(__name__)

SUPPORTED_ENCODINGS = ("utf-8", "utf-8-sig", "cp1252", "latin-1")


class TxtExtractor:
    """Extracts plain text with robust encoding recovery."""

    def extract(self, content: bytes, filename: str = "document.txt") -> ExtractionResult:
        """Extract text and paragraphs from raw bytes."""
        if not content:
            raise EmptyDocumentError(f"Text file '{filename}' is empty.")

        decoded_text: str | None = None
        matched_encoding: str | None = None

        for encoding in SUPPORTED_ENCODINGS:
            try:
                decoded_text = content.decode(encoding)
                matched_encoding = encoding
                break
            except (UnicodeDecodeError, LookupError):
                continue

        if decoded_text is None:
            raise CorruptedFileError(
                f"Text file '{filename}' could not be decoded with any supported encoding (UTF-8, CP1252, Latin-1)."
            )

        # Normalize line endings
        normalized = decoded_text.replace("\r\n", "\n").replace("\r", "\n")
        stripped = normalized.strip()

        if not stripped:
            raise EmptyDocumentError(f"Text file '{filename}' contains only whitespace.")

        # Split into paragraph sections by double-newline
        raw_paragraphs = [p.strip() for p in normalized.split("\n\n") if p.strip()]
        sections: list[ExtractionSection] = []

        for p_idx, para in enumerate(raw_paragraphs):
            sections.append(
                ExtractionSection(
                    content=para,
                    heading_hierarchy=[],
                    section_type="paragraph",
                )
            )

        metadata: dict[str, Any] = {
            "encoding": matched_encoding,
            "line_count": len(normalized.split("\n")),
            "paragraph_count": len(sections),
        }

        return ExtractionResult(
            text=stripped,
            sections=sections,
            metadata=metadata,
            source_type="txt",
        )
