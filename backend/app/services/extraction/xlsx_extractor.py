"""Excel (XLSX) Document Extractor for CleverCrest AI (Module 11).

Extracts worksheet data from Microsoft Excel (.xlsx) files, preserving sheet names,
row numbers, and tabular structure as clean structured text.
"""

import io
import logging
from typing import Any

import openpyxl

from app.services.extraction.models import (
    CorruptedFileError,
    EmptyDocumentError,
    ExtractionResult,
    ExtractionSection,
)

logger = logging.getLogger(__name__)

MAX_XLSX_SHEETS = 50
MAX_XLSX_ROWS = 50000


class XlsxExtractor:
    """Extracts tabular worksheets from Excel workbooks."""

    def extract(self, content: bytes, filename: str = "spreadsheet.xlsx") -> ExtractionResult:
        """Extract text and sheet sections from raw XLSX bytes."""
        if not content:
            raise EmptyDocumentError(f"XLSX file '{filename}' is empty.")

        try:
            wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True, read_only=True)
        except Exception as exc:
            raise CorruptedFileError(f"Invalid or corrupted XLSX file '{filename}': {exc}") from exc

        sheet_names = wb.sheetnames
        if not sheet_names:
            raise EmptyDocumentError(f"XLSX file '{filename}' contains 0 sheets.")
        if len(sheet_names) > MAX_XLSX_SHEETS:
            raise CorruptedFileError(
                f"XLSX file '{filename}' exceeds maximum allowable sheet limit of {MAX_XLSX_SHEETS} (found {len(sheet_names)})."
            )

        sections: list[ExtractionSection] = []
        total_rows_extracted = 0

        for sheet_name in sheet_names:
            sheet = wb[sheet_name]
            rows_data: list[str] = []
            min_row = None
            max_row = None

            try:
                for row_idx, row in enumerate(sheet.iter_rows(values_only=True), start=1):
                    if total_rows_extracted >= MAX_XLSX_ROWS:
                        raise CorruptedFileError(
                            f"XLSX file '{filename}' exceeds maximum allowable row limit of {MAX_XLSX_ROWS}."
                        )
                    # Check if row has any non-None / non-empty cell
                    cell_values = [str(c).strip() if c is not None else "" for c in row]
                    # Trim trailing empty cells
                    while cell_values and not cell_values[-1]:
                        cell_values.pop()

                    if not any(cell_values):
                        continue

                    if min_row is None:
                        min_row = row_idx
                    max_row = row_idx
                    total_rows_extracted += 1

                    row_str = "| " + " | ".join(cell_values) + " |"
                    rows_data.append(row_str)

                    # Add markdown header separator after first non-empty row if more rows follow
                    if len(rows_data) == 1 and len(cell_values) > 0:
                        separator = "| " + " | ".join(["---"] * len(cell_values)) + " |"
                        rows_data.append(separator)

            except Exception as sheet_err:
                logger.warning("Error reading sheet '%s' in '%s': %s", sheet_name, filename, sheet_err)

            if rows_data:
                sheet_content = f"### Sheet: {sheet_name}\n" + "\n".join(rows_data)
                sections.append(
                    ExtractionSection(
                        content=sheet_content,
                        sheet_name=sheet_name,
                        row_start=min_row,
                        row_end=max_row,
                        heading_hierarchy=[sheet_name],
                        section_type="spreadsheet",
                    )
                )

        try:
            wb.close()
        except Exception:
            pass

        full_text = "\n\n".join(s.content for s in sections).strip()
        if not full_text:
            raise EmptyDocumentError(f"XLSX file '{filename}' contains no extractable data or rows.")

        metadata: dict[str, Any] = {
            "sheet_count": len(sheet_names),
            "sheet_names": sheet_names,
            "extracted_rows": total_rows_extracted,
        }

        return ExtractionResult(
            text=full_text,
            sections=sections,
            metadata=metadata,
            source_type="xlsx",
        )
