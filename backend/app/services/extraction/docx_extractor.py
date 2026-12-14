"""DOCX Document Extractor for CleverCrest AI (Module 11).

Extracts text, headings, and structured tables from Microsoft Word (.docx) files,
preserving heading hierarchy and tabular relationships.
"""

import io
import logging
from typing import Any

import docx
from docx.opc.exceptions import PackageNotFoundError

from app.services.extraction.models import (
    CorruptedFileError,
    EmptyDocumentError,
    ExtractionResult,
    ExtractionSection,
)
from app.services.extraction.ocr_service import get_ocr_service

logger = logging.getLogger(__name__)

MAX_DOCX_ELEMENTS = 20000


def _format_table_as_markdown(table: docx.table.Table) -> str:
    """Render a Word table into a readable markdown-like tabular text representation."""
    rows_text: list[str] = []
    col_count = len(table.columns) if table.columns else 0

    for row_idx, row in enumerate(table.rows):
        cells = [cell.text.replace("\n", " ").strip() for cell in row.cells]
        row_str = "| " + " | ".join(cells) + " |"
        rows_text.append(row_str)

        # Insert markdown header separator after first row if multiple rows exist
        if row_idx == 0 and len(table.rows) > 1 and col_count > 0:
            separator = "| " + " | ".join(["---"] * col_count) + " |"
            rows_text.append(separator)

    return "\n".join(rows_text)


class DocxExtractor:
    """Extracts text, headings, and tables from DOCX documents while preserving document hierarchy."""

    def extract(self, content: bytes, filename: str = "document.docx") -> ExtractionResult:
        """Extract text and structural sections from raw DOCX bytes."""
        if not content:
            raise EmptyDocumentError(f"DOCX file '{filename}' is empty.")

        try:
            doc = docx.Document(io.BytesIO(content))
        except PackageNotFoundError as exc:
            raise CorruptedFileError(f"Invalid or corrupted DOCX package in '{filename}': {exc}") from exc
        except Exception as exc:
            raise CorruptedFileError(f"Failed to parse DOCX file '{filename}': {exc}") from exc

        sections: list[ExtractionSection] = []
        current_h1: str | None = None
        current_h2: str | None = None
        current_h3: str | None = None

        paragraph_count = 0
        heading_count = 0
        table_count = 0

        # Iterate over child elements in document body order (paragraphs and tables)
        for element in doc.element.body:
            if (paragraph_count + heading_count + table_count) >= MAX_DOCX_ELEMENTS:
                raise CorruptedFileError(
                    f"DOCX file '{filename}' exceeds maximum allowable content element limit of {MAX_DOCX_ELEMENTS}."
                )
            tag = element.tag.lower()
            if tag.endswith("p"):
                # Paragraph element
                p = docx.text.paragraph.Paragraph(element, doc)
                text = p.text.strip()
                if not text:
                    continue

                style_name = (p.style.name or "").lower() if p.style else ""

                if "heading 1" in style_name:
                    current_h1 = text
                    current_h2 = None
                    current_h3 = None
                    heading_count += 1
                    sections.append(
                        ExtractionSection(
                            content=text,
                            heading_hierarchy=[current_h1],
                            section_type="heading",
                        )
                    )
                elif "heading 2" in style_name:
                    current_h2 = text
                    current_h3 = None
                    heading_count += 1
                    hierarchy = [h for h in [current_h1, current_h2] if h]
                    sections.append(
                        ExtractionSection(
                            content=text,
                            heading_hierarchy=hierarchy,
                            section_type="heading",
                        )
                    )
                elif "heading 3" in style_name:
                    current_h3 = text
                    heading_count += 1
                    hierarchy = [h for h in [current_h1, current_h2, current_h3] if h]
                    sections.append(
                        ExtractionSection(
                            content=text,
                            heading_hierarchy=hierarchy,
                            section_type="heading",
                        )
                    )
                else:
                    paragraph_count += 1
                    hierarchy = [h for h in [current_h1, current_h2, current_h3] if h]
                    sections.append(
                        ExtractionSection(
                            content=text,
                            heading_hierarchy=hierarchy,
                            section_type="paragraph",
                        )
                    )

            elif tag.endswith("tbl"):
                # Table element
                t = docx.table.Table(element, doc)
                table_text = _format_table_as_markdown(t).strip()
                if table_text:
                    table_count += 1
                    hierarchy = [h for h in [current_h1, current_h2, current_h3] if h]
                    sections.append(
                        ExtractionSection(
                            content=table_text,
                            heading_hierarchy=hierarchy,
                            section_type="table",
                        )
                    )

        # Extract embedded images and run local OCR if available
        ocr_service = get_ocr_service()
        embedded_images_found = 0
        embedded_images_ocr_count = 0
        ocr_applied = False

        try:
            image_parts = [
                p for p in doc.part.related_parts.values()
                if hasattr(p, "content_type") and p.content_type.startswith("image/")
            ]
            embedded_images_found = len(image_parts)

            if ocr_service.is_available() and image_parts:
                # Limit to 20 images to prevent unbounded processing on huge documents
                for idx, img_part in enumerate(image_parts[:20]):
                    img_blob = getattr(img_part, "blob", None)
                    if not img_blob or len(img_blob) < 200:
                        continue
                    try:
                        img_text = ocr_service.extract_text_from_image(img_blob).strip()
                        if img_text:
                            embedded_images_ocr_count += 1
                            ocr_applied = True
                            hierarchy = [h for h in [current_h1, current_h2, current_h3] if h]
                            sections.append(
                                ExtractionSection(
                                    content=f"[Embedded Image {idx + 1} OCR]:\n{img_text}",
                                    heading_hierarchy=hierarchy,
                                    section_type="embedded_image",
                                )
                            )
                    except Exception as ocr_err:
                        logger.warning("OCR failed on embedded image %d in '%s': %s", idx + 1, filename, ocr_err)
        except Exception as img_err:
            logger.warning("Failed to inspect embedded images in '%s': %s", filename, img_err)

        full_text = "\n\n".join(s.content for s in sections).strip()
        if not full_text:
            raise EmptyDocumentError(f"DOCX file '{filename}' contains no extractable text.")

        metadata: dict[str, Any] = {
            "paragraph_count": paragraph_count,
            "heading_count": heading_count,
            "table_count": table_count,
            "embedded_images_found": embedded_images_found,
            "embedded_images_ocr_count": embedded_images_ocr_count,
            "ocr_applied": ocr_applied,
        }

        # Core properties
        try:
            core_props = doc.core_properties
            if core_props.title:
                metadata["title"] = core_props.title
            if core_props.author:
                metadata["author"] = core_props.author
        except Exception:
            pass

        return ExtractionResult(
            text=full_text,
            sections=sections,
            metadata=metadata,
            source_type="docx",
        )
