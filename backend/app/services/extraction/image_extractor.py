"""Image Document Extractor for CleverCrest AI (Module 11).

Validates image formats (PNG, JPG, JPEG, WEBP) using Pillow and performs local Tesseract OCR
to extract textual contents. Traps missing OCR binary, invalid images, and empty results.
"""

import io
import logging
from typing import Any

from PIL import Image, UnidentifiedImageError

from app.services.extraction.models import (
    CorruptedFileError,
    EmptyDocumentError,
    ExtractionResult,
    ExtractionSection,
    OcrUnavailableError,
)
from app.services.extraction.ocr_service import get_ocr_service

logger = logging.getLogger(__name__)

MAX_IMAGE_PIXELS = 50_000_000
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


class ImageExtractor:
    """Extracts text from images using local Tesseract OCR."""

    def extract(self, content: bytes, filename: str = "image.png") -> ExtractionResult:
        """Validate image and perform OCR extraction."""
        if not content:
            raise EmptyDocumentError(f"Image file '{filename}' is empty.")

        # 1. Verify image integrity with Pillow
        try:
            with Image.open(io.BytesIO(content)) as img:
                img.verify()
        except Image.DecompressionBombError as exc:
            raise CorruptedFileError(f"Decompression bomb detected in image '{filename}': {exc}") from exc
        except UnidentifiedImageError as exc:
            raise CorruptedFileError(f"Unrecognized or corrupted image format in '{filename}': {exc}") from exc
        except Exception as exc:
            raise CorruptedFileError(f"Failed to read image '{filename}': {exc}") from exc

        # 2. Reopen image for processing (verify() closes/invalidates the stream)
        try:
            img = Image.open(io.BytesIO(content))
            width, height = img.size
            if (width * height) > MAX_IMAGE_PIXELS:
                raise CorruptedFileError(
                    f"Image '{filename}' resolution ({width}x{height}) exceeds maximum limit of {MAX_IMAGE_PIXELS} pixels."
                )
            img_format = img.format or "UNKNOWN"
            img_mode = img.mode
        except CorruptedFileError:
            raise
        except Image.DecompressionBombError as exc:
            raise CorruptedFileError(f"Decompression bomb detected in image '{filename}': {exc}") from exc
        except Exception as exc:
            raise CorruptedFileError(f"Failed opening verified image '{filename}': {exc}") from exc

        # 3. Check OCR availability
        ocr_service = get_ocr_service()
        if not ocr_service.is_available():
            raise OcrUnavailableError(
                f"Cannot extract text from image '{filename}': local Tesseract OCR binary is not installed or OCR is disabled."
            )

        # 4. Perform OCR
        raw_ocr_text = ocr_service.extract_text_from_image(img)
        raw_lines = [line.strip() for line in raw_ocr_text.splitlines() if line.strip()]

        if not raw_lines:
            raise EmptyDocumentError(f"Image file '{filename}' contains no extractable text after OCR.")

        # Structure diagram content with clear section headers to improve semantic embedding
        clean_text = "\n".join(raw_lines)
        diagram_title = filename.rsplit(".", 1)[0] if filename else "Diagram"
        structured_content = f"[Visual Content & Diagram Extraction: {diagram_title}]\n{clean_text}"

        section = ExtractionSection(
            content=structured_content,
            ocr_applied=True,
            section_type="image_diagram",
            heading_hierarchy=[f"Visual Diagram: {diagram_title}"],
        )

        metadata: dict[str, Any] = {
            "image_width": width,
            "image_height": height,
            "image_format": img_format,
            "image_mode": img_mode,
            "ocr_used": True,
            "diagram_title": diagram_title,
        }

        return ExtractionResult(
            text=structured_content,
            sections=[section],
            metadata=metadata,
            source_type="image",
        )
