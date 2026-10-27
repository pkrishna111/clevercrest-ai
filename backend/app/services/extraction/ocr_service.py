"""Local Tesseract OCR integration service for CleverCrest AI (Module 11).

Provides local, privacy-preserving optical character recognition with executable auto-detection,
configurable timeouts, language selection, robust error trapping, and an injectable adapter
pattern for testing environments where the Tesseract binary is not installed.
"""

import io
import logging
import os
from pathlib import Path
import shutil
from typing import Any

from PIL import Image
import pytesseract

from app.core.config import settings
from app.services.extraction.models import (
    OcrExecutionError,
    OcrUnavailableError,
)

logger = logging.getLogger(__name__)

# Standard default Tesseract installation paths on Windows
WINDOWS_DEFAULT_TESSERACT_PATHS = [
    Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
    Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Tesseract-OCR" / "tesseract.exe",
]


class OcrService:
    """Service wrapper managing local Tesseract OCR detection, execution, and error handling."""

    def __init__(
        self,
        tesseract_cmd: str | None = None,
        enabled: bool | None = None,
        timeout_seconds: int | None = None,
        default_language: str | None = None,
    ):
        self.enabled = enabled if enabled is not None else settings.ocr_enabled
        self.timeout_seconds = timeout_seconds or settings.ocr_timeout_seconds
        self.default_language = default_language or settings.ocr_default_language
        self._custom_cmd = tesseract_cmd or settings.tesseract_cmd
        self._binary_path: str | None = None
        self._resolved: bool = False

    def _resolve_binary(self) -> str | None:
        """Find the executable path for Tesseract on the current host system."""
        if self._resolved:
            return self._binary_path

        # 1. Check custom path from settings or constructor
        if self._custom_cmd and Path(self._custom_cmd).is_file():
            self._binary_path = str(self._custom_cmd)
            self._resolved = True
            pytesseract.pytesseract.tesseract_cmd = self._binary_path
            return self._binary_path

        # 2. Check system PATH
        path_binary = shutil.which("tesseract")
        if path_binary:
            self._binary_path = path_binary
            self._resolved = True
            pytesseract.pytesseract.tesseract_cmd = self._binary_path
            return self._binary_path

        # 3. Check well-known Windows locations
        for win_path in WINDOWS_DEFAULT_TESSERACT_PATHS:
            if win_path.is_file():
                self._binary_path = str(win_path)
                self._resolved = True
                pytesseract.pytesseract.tesseract_cmd = self._binary_path
                return self._binary_path

        self._resolved = True
        self._binary_path = None
        return None

    def is_available(self) -> bool:
        """Check if OCR is enabled and the Tesseract binary is executable."""
        if not self.enabled:
            return False

        binary = self._resolve_binary()
        if not binary:
            return False

        try:
            # Verify executable responds
            version = pytesseract.get_tesseract_version()
            return bool(version)
        except Exception as exc:
            logger.warning("Tesseract binary detected at %s but failed verification: %s", binary, exc)
            return False

    def extract_text_from_image(
        self,
        image_or_bytes: Image.Image | bytes,
        language: str | None = None,
        timeout: int | None = None,
    ) -> str:
        """Perform OCR on an image or raw image bytes."""
        if not self.is_available():
            raise OcrUnavailableError(
                "OCR processing cannot proceed: local Tesseract OCR binary was not found or OCR is disabled."
            )

        lang = language or self.default_language
        tout = timeout or self.timeout_seconds

        # Convert bytes to PIL Image if needed
        pil_img: Image.Image
        if isinstance(image_or_bytes, bytes):
            try:
                pil_img = Image.open(io.BytesIO(image_or_bytes))
            except Exception as exc:
                raise OcrExecutionError(f"Failed to open image bytes for OCR: {exc}") from exc
        else:
            pil_img = image_or_bytes

        try:
            # Ensure RGB or L mode for pytesseract
            if pil_img.mode not in ("RGB", "L", "RGBA"):
                pil_img = pil_img.convert("RGB")

            raw_text = pytesseract.image_to_string(
                pil_img,
                lang=lang,
                timeout=tout,
            )
            return raw_text or ""
        except pytesseract.TesseractNotFoundError as exc:
            raise OcrUnavailableError("Tesseract binary not found during OCR execution.") from exc
        except pytesseract.TesseractTimeoutError as exc:
            raise OcrExecutionError(f"OCR execution timed out after {tout} seconds.") from exc
        except Exception as exc:
            raise OcrExecutionError(f"OCR execution failed: {exc}") from exc


# ---------------------------------------------------------------------------
# Global Singleton & Dependency Injection Adapter for Testing
# ---------------------------------------------------------------------------

_ocr_service_instance: OcrService | None = None


def get_ocr_service() -> OcrService:
    """Return the active OcrService singleton or test mock."""
    global _ocr_service_instance
    if _ocr_service_instance is None:
        _ocr_service_instance = OcrService()
    return _ocr_service_instance


def override_ocr_service(service: OcrService | None) -> None:
    """Inject a mock or custom OcrService for automated tests."""
    global _ocr_service_instance
    _ocr_service_instance = service
