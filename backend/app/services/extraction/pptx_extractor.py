"""PowerPoint (PPTX) Document Extractor for CleverCrest AI (Module 11).

Extracts slide-by-slide titles, text frames, shapes, and embedded tables from Microsoft PowerPoint (.pptx)
files, preserving slide provenance and presentation outline structure.
"""

import io
import logging
from typing import Any

import pptx
from pptx.exc import PackageNotFoundError

from app.services.extraction.models import (
    CorruptedFileError,
    EmptyDocumentError,
    ExtractionResult,
    ExtractionSection,
)

logger = logging.getLogger(__name__)

MAX_PPTX_SLIDES = 500


def _format_pptx_table_as_markdown(table: pptx.table.Table) -> str:
    """Render a PowerPoint table into markdown tabular text."""
    rows_text: list[str] = []
    col_count = len(table.columns) if table.columns else 0

    for row_idx, row in enumerate(table.rows):
        cells = [cell.text.replace("\n", " ").strip() for cell in row.cells]
        row_str = "| " + " | ".join(cells) + " |"
        rows_text.append(row_str)

        if row_idx == 0 and len(table.rows) > 1 and col_count > 0:
            separator = "| " + " | ".join(["---"] * col_count) + " |"
            rows_text.append(separator)

    return "\n".join(rows_text)


class PptxExtractor:
    """Extracts text and presentation structure from PPTX files."""

    def extract(self, content: bytes, filename: str = "presentation.pptx") -> ExtractionResult:
        """Extract text and structural sections from raw PPTX bytes."""
        if not content:
            raise EmptyDocumentError(f"PPTX file '{filename}' is empty.")

        try:
            prs = pptx.Presentation(io.BytesIO(content))
        except PackageNotFoundError as exc:
            raise CorruptedFileError(f"Invalid or corrupted PPTX package in '{filename}': {exc}") from exc
        except Exception as exc:
            raise CorruptedFileError(f"Failed to parse PPTX file '{filename}': {exc}") from exc

        total_slides = len(prs.slides)
        if total_slides == 0:
            raise EmptyDocumentError(f"PPTX file '{filename}' contains 0 slides.")
        if total_slides > MAX_PPTX_SLIDES:
            raise CorruptedFileError(
                f"PPTX file '{filename}' exceeds maximum allowable slide limit of {MAX_PPTX_SLIDES} (found {total_slides})."
            )

        sections: list[ExtractionSection] = []

        for slide_idx, slide in enumerate(prs.slides):
            slide_num = slide_idx + 1
            slide_title: str | None = None
            slide_elements: list[str] = []

            # Check if slide has a dedicated title shape
            if slide.shapes.title and slide.shapes.title.text.strip():
                slide_title = slide.shapes.title.text.strip()
                slide_elements.append(f"# {slide_title}")

            for shape in slide.shapes:
                # Avoid re-adding the title shape if already processed
                if shape == slide.shapes.title:
                    continue

                if shape.has_text_frame:
                    tf_text = shape.text.strip()
                    if tf_text:
                        slide_elements.append(tf_text)

                elif shape.has_table:
                    tbl_text = _format_pptx_table_as_markdown(shape.table).strip()
                    if tbl_text:
                        slide_elements.append(tbl_text)

            slide_text = "\n\n".join(slide_elements).strip()
            if slide_text:
                sections.append(
                    ExtractionSection(
                        content=slide_text,
                        slide_number=slide_num,
                        heading_hierarchy=[slide_title] if slide_title else [],
                        section_type="slide",
                    )
                )

        full_text = "\n\n".join(s.content for s in sections).strip()
        if not full_text:
            raise EmptyDocumentError(f"PPTX file '{filename}' contains no extractable text.")

        metadata: dict[str, Any] = {
            "total_slides": total_slides,
            "extracted_slides": len(sections),
        }

        # Core properties
        try:
            core_props = prs.core_properties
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
            source_type="pptx",
        )
