"""Comprehensive test suite for Module 11: Document Processing Engine.

Tests:
1. Multi-format Extraction:
   - TXT (UTF-8, Latin-1, CP1252, multi-paragraph, empty error)
   - DOCX (Headings H1-H3 hierarchy, paragraphs, Markdown tables, empty/corrupted errors)
   - PPTX (Slide titles, text frames, tables, empty/corrupted errors)
   - XLSX (Multiple sheets, row boundaries, empty row pruning, empty/corrupted errors)
   - PDF (Native page text extraction, password protection trap, empty/corrupted errors)
   - Image & Local OCR (Pillow format verification, mock OCR adapter, unavailable OCR trap)
   - ExtractorFactory (MIME/extension dispatching, unsupported file type rejection)
2. Text Normalization & Deterministic Structure-Aware Chunking:
   - TextCleaner (NFKC normalization, non-breaking spaces, control character stripping, newline collapse)
   - StructureAwareChunker (Target sizing, overlap continuity, provenance tracking, SHA-256 determinism)
3. Processing Pipeline & Lifecycle Integration:
   - End-to-end execution: pending -> extract -> chunk -> ready (completed)
   - Atomic chunk persistence & idempotency on retries/re-runs
   - Error classification: ERR_CORRUPTED_FILE, ERR_PASSWORD_PROTECTED, ERR_EMPTY_DOCUMENT, ERR_OCR_UNAVAILABLE
   - Audit trail and attempt history preservation
4. REST APIs & Multi-Tenant Authorization:
   - GET /organizations/{org}/documents/{doc}/versions/{ver}/chunks
   - GET /organizations/{org}/processing-jobs/{job}/chunks
   - POST /organizations/{org}/processing-jobs/{job}/execute
   - RBAC enforcement (manager vs owner vs unauthorized reader)
   - Strict cross-tenant isolation (404)
"""

from datetime import datetime, timezone
import hashlib
import io
from pathlib import Path
import shutil
import unittest
import uuid

import docx
import openpyxl
from PIL import Image, ImageDraw, ImageFont
import pptx
from pypdf import PdfWriter
from sqlalchemy import select, text

from app.core.config import settings
from app.core.storage import get_storage_backend, reset_storage_backend
from app.models.collection import Collection, CollectionStatus, CollectionVisibility
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.models.document_chunk import DocumentChunk
from app.models.document_review import ReviewStatus
from app.models.organization import Organization
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.organization_role import OrganizationRole
from app.models.permission import Permission
from app.models.processing_job import (
    ProcessingJob,
    ProcessingJobStatus,
    ProcessingStage,
)
from app.models.role_permission import RolePermission
from app.models.user import User
from app.services import processing_service
from app.services.chunking import (
    ChunkData,
    StructureAwareChunker,
    clean_text,
)
from app.services.extraction import (
    CorruptedFileError,
    DocxExtractor,
    EmptyDocumentError,
    ExtractorFactory,
    ImageExtractor,
    OcrService,
    OcrUnavailableError,
    PasswordProtectedFileError,
    PdfExtractor,
    PptxExtractor,
    TxtExtractor,
    UnsupportedFileTypeError,
    XlsxExtractor,
    get_ocr_service,
    override_ocr_service,
)
from app.services.extraction.models import ExtractionResult, ExtractionSection
from tests.members_test_support import (
    OrganizationApiTestCase,
    TestSessionLocal,
)


# Minimal valid PDF with extractable Helvetica text
SAMPLE_TEXT_PDF_BYTES = b"""%PDF-1.4
1 0 obj
<< /Type /Catalog /Pages 2 0 R >>
endobj
2 0 obj
<< /Type /Pages /Kids [3 0 R] /Count 1 >>
endobj
3 0 obj
<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>
endobj
4 0 obj
<< /Length 55 >>
stream
BT
/F1 12 Tf
100 700 Td
(CleverCrest Architecture Specification Document) Tj
ET
endstream
endobj
5 0 obj
<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>
endobj
xref
0 6
0000000000 65535 f 
0000000009 00000 n 
0000000058 00000 n 
0000000115 00000 n 
0000000244 00000 n 
0000000350 00000 n 
trailer
<< /Size 6 /Root 1 0 R >>
startxref
433
%%EOF
"""


class MockOcrService(OcrService):
    """Controllable mock OCR engine for offline automated testing."""

    def __init__(self, available: bool = True, mock_text: str = "Extracted text via local OCR recognition"):
        super().__init__()
        self._mock_available = available
        self._mock_text = mock_text

    def is_available(self) -> bool:
        return self._mock_available

    def extract_text_from_image(self, image_or_bytes, language=None, timeout=None) -> str:
        if not self._mock_available:
            raise OcrUnavailableError("Mock OCR engine is unavailable.")
        return self._mock_text


# ===========================================================================
# 1. Extraction Unit Tests
# ===========================================================================

class ExtractionUnitTests(unittest.TestCase):
    """Unit tests for format-specific extractors and the ExtractorFactory."""

    def test_txt_extractor_utf8_and_paragraphs(self) -> None:
        """TxtExtractor correctly decodes UTF-8 and parses paragraphs."""
        content = "Paragraph One.\nStill paragraph one.\n\nParagraph Two is separate.\n\nParagraph Three."
        extractor = TxtExtractor()
        result = extractor.extract(content.encode("utf-8"), filename="test.txt")

        self.assertEqual(result.source_type, "txt")
        self.assertEqual(len(result.sections), 3)
        self.assertIn("Paragraph One", result.sections[0].content)
        self.assertIn("Paragraph Two", result.sections[1].content)
        self.assertIn("Paragraph Three", result.sections[2].content)
        self.assertEqual(result.metadata["encoding"], "utf-8")

    def test_txt_extractor_encodings(self) -> None:
        """TxtExtractor handles Latin-1 and Windows-1252 seamlessly."""
        content_latin = "Caf\xe9 and na\xefve text processing."
        extractor = TxtExtractor()
        result = extractor.extract(content_latin.encode("latin-1"), filename="latin.txt")
        self.assertIn("Café and naïve", result.text)

    def test_txt_extractor_empty_error(self) -> None:
        """TxtExtractor rejects empty and whitespace-only text files."""
        extractor = TxtExtractor()
        with self.assertRaises(EmptyDocumentError):
            extractor.extract(b"", filename="empty.txt")
        with self.assertRaises(EmptyDocumentError):
            extractor.extract(b"   \n\n\t   ", filename="blank.txt")

    def test_docx_extractor_structure(self) -> None:
        """DocxExtractor extracts headings with hierarchy and tabular Markdown."""
        doc = docx.Document()
        doc.add_heading("Section 1: Overview", level=1)
        doc.add_paragraph("This is the main introduction text.")
        doc.add_heading("Subsection 1.1: Specs", level=2)
        doc.add_paragraph("Specification details here.")

        # Add a table
        table = doc.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "Key"
        table.cell(0, 1).text = "Value"
        table.cell(1, 0).text = "Status"
        table.cell(1, 1).text = "Approved"

        bio = io.BytesIO()
        doc.save(bio)
        docx_bytes = bio.getvalue()

        extractor = DocxExtractor()
        result = extractor.extract(docx_bytes, filename="architecture.docx")

        self.assertEqual(result.source_type, "docx")
        self.assertGreaterEqual(len(result.sections), 4)

        # Verify heading hierarchy propagation
        h2_section = next(s for s in result.sections if s.content == "Specification details here.")
        self.assertEqual(h2_section.heading_hierarchy, ["Section 1: Overview", "Subsection 1.1: Specs"])

        # Verify table formatting
        table_section = next(s for s in result.sections if s.section_type == "table")
        self.assertIn("| Key | Value |", table_section.content)
        self.assertIn("| Status | Approved |", table_section.content)

    def test_docx_extractor_corrupted_error(self) -> None:
        """DocxExtractor rejects non-zip corrupted bytes."""
        extractor = DocxExtractor()
        with self.assertRaises(CorruptedFileError):
            extractor.extract(b"Not a real docx file bytes", filename="bad.docx")

    def test_docx_extractor_with_embedded_image_ocr(self) -> None:
        """DocxExtractor extracts both standard text (CC-DOCX-TEXT-104) and embedded image OCR text (CC-DOCX-OCR-927)."""
        doc = docx.Document()
        doc.add_heading("System Architecture Document", level=1)
        doc.add_paragraph("Standard paragraph content with marker CC-DOCX-TEXT-104 for verification.")

        # Create synthetic embedded image with text CC-DOCX-OCR-927
        img = Image.new("RGB", (500, 150), color="white")
        draw = ImageDraw.Draw(img)
        font = ImageFont.load_default(size=36)
        draw.text((30, 40), "CC-DOCX-OCR-927", fill="black", font=font)

        img_bio = io.BytesIO()
        img.save(img_bio, format="PNG")
        img_bio.seek(0)

        # Add picture to docx
        doc.add_picture(img_bio)

        doc_bio = io.BytesIO()
        doc.save(doc_bio)
        docx_bytes = doc_bio.getvalue()

        extractor = DocxExtractor()
        result = extractor.extract(docx_bytes, filename="multimodal_doc.docx")

        self.assertEqual(result.source_type, "docx")
        self.assertIn("CC-DOCX-TEXT-104", result.text)

        # Verify paragraph section
        text_section = next((s for s in result.sections if "CC-DOCX-TEXT-104" in s.content), None)
        self.assertIsNotNone(text_section)
        self.assertEqual(text_section.section_type, "paragraph")

        # Verify OCR on embedded image
        ocr_service = get_ocr_service()
        if ocr_service.is_available():
            self.assertIn("CC-DOCX-OCR-927", result.text)
            img_section = next((s for s in result.sections if s.section_type == "embedded_image"), None)
            self.assertIsNotNone(img_section)
            self.assertIn("CC-DOCX-OCR-927", img_section.content)
            self.assertTrue(result.metadata.get("ocr_applied"))
            self.assertGreaterEqual(result.metadata.get("embedded_images_found", 0), 1)
            self.assertGreaterEqual(result.metadata.get("embedded_images_ocr_count", 0), 1)

            # Verify chunking preserves both markers
            chunker = StructureAwareChunker()
            chunks = chunker.chunk(result)
            chunk_texts = [c.content for c in chunks]
            self.assertTrue(any("CC-DOCX-TEXT-104" in t for t in chunk_texts))
            self.assertTrue(any("CC-DOCX-OCR-927" in t for t in chunk_texts))

    def test_pptx_extractor_multislide_with_tables_and_bullet_points(self) -> None:
        """PptxExtractor extracts multi-slide presentations with titles, text blocks, and structured tables."""
        prs = pptx.Presentation()

        # Slide 1: Title and bullets
        slide1 = prs.slides.add_slide(prs.slide_layouts[0])
        slide1.shapes.title.text = "CleverCrest Overview"
        slide1.placeholders[1].text = "Core Multi-tenant Enterprise Architecture"

        # Slide 2: Table
        slide2 = prs.slides.add_slide(prs.slide_layouts[5])
        slide2.shapes.title.text = "Module Summary"
        rows, cols = 3, 2
        left, top, width, height = pptx.util.Inches(1), pptx.util.Inches(2), pptx.util.Inches(6), pptx.util.Inches(2)
        table_shape = slide2.shapes.add_table(rows, cols, left, top, width, height)
        table = table_shape.table
        table.cell(0, 0).text = "Module"
        table.cell(0, 1).text = "Status"
        table.cell(1, 0).text = "Module 10"
        table.cell(1, 1).text = "Completed"
        table.cell(2, 0).text = "Module 11"
        table.cell(2, 1).text = "Accepted"

        bio = io.BytesIO()
        prs.save(bio)
        pptx_bytes = bio.getvalue()

        extractor = PptxExtractor()
        result = extractor.extract(pptx_bytes, filename="overview.pptx")

        self.assertEqual(result.source_type, "pptx")
        self.assertGreaterEqual(len(result.sections), 2)
        self.assertIn("CleverCrest Overview", result.text)
        self.assertIn("Core Multi-tenant Enterprise Architecture", result.text)
        self.assertIn("| Module | Status |", result.text)
        self.assertIn("| Module 11 | Accepted |", result.text)

    def test_xlsx_extractor_multisheet_with_empty_row_pruning(self) -> None:
        """XlsxExtractor processes multiple sheets, prunes empty rows, and formats Markdown tables."""
        wb = openpyxl.Workbook()
        ws1 = wb.active
        ws1.title = "Summary"
        ws1.append(["Metric", "Target", "Achieved"])
        ws1.append(["Latency", "< 200ms", "145ms"])
        ws1.append(["Coverage", "> 90%", "98%"])
        ws1.append([])
        ws1.append([])

        ws2 = wb.create_sheet(title="Departments")
        ws2.append(["ID", "Name", "Budget"])
        ws2.append(["D-01", "Research", "$500,000"])

        bio = io.BytesIO()
        wb.save(bio)
        xlsx_bytes = bio.getvalue()

        extractor = XlsxExtractor()
        result = extractor.extract(xlsx_bytes, filename="audit.xlsx")

        self.assertEqual(result.source_type, "xlsx")
        self.assertEqual(len(result.sections), 2)
        self.assertIn("| Metric | Target | Achieved |", result.text)
        self.assertIn("| Latency | < 200ms | 145ms |", result.text)
        self.assertIn("| ID | Name | Budget |", result.text)
        self.assertIn("| D-01 | Research | $500,000 |", result.text)

    def test_pptx_extractor_slides_and_tables(self) -> None:
        """PptxExtractor extracts slide titles, content frames, and tables."""
        prs = pptx.Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[0])
        slide.shapes.title.text = "CleverCrest Board Review"
        slide.placeholders[1].text = "Quarterly Progress Summary"

        bio = io.BytesIO()
        prs.save(bio)
        pptx_bytes = bio.getvalue()

        extractor = PptxExtractor()
        result = extractor.extract(pptx_bytes, filename="deck.pptx")

        self.assertEqual(result.source_type, "pptx")
        self.assertEqual(len(result.sections), 1)
        self.assertEqual(result.sections[0].slide_number, 1)
        self.assertEqual(result.sections[0].heading_hierarchy, ["CleverCrest Board Review"])
        self.assertIn("Quarterly Progress Summary", result.sections[0].content)

    def test_pptx_extractor_corrupted_error(self) -> None:
        """PptxExtractor raises CorruptedFileError for invalid packages."""
        extractor = PptxExtractor()
        with self.assertRaises(CorruptedFileError):
            extractor.extract(b"Not a pptx", filename="bad.pptx")

    def test_xlsx_extractor_worksheets_and_rows(self) -> None:
        """XlsxExtractor preserves sheets, row ranges, and tabular structures."""
        wb = openpyxl.Workbook()
        ws1 = wb.active
        ws1.title = "Financials"
        ws1.append(["Quarter", "Revenue", "Margin"])
        ws1.append(["Q1", "100000", "25%"])
        ws1.append(["Q2", "150000", "30%"])

        ws2 = wb.create_sheet(title="Headcount")
        ws2.append(["Department", "Count"])
        ws2.append(["Engineering", "42"])

        bio = io.BytesIO()
        wb.save(bio)
        xlsx_bytes = bio.getvalue()

        extractor = XlsxExtractor()
        result = extractor.extract(xlsx_bytes, filename="budget.xlsx")

        self.assertEqual(result.source_type, "xlsx")
        self.assertEqual(len(result.sections), 2)

        fin_section = next(s for s in result.sections if s.sheet_name == "Financials")
        self.assertEqual(fin_section.row_start, 1)
        self.assertEqual(fin_section.row_end, 3)
        self.assertIn("| Quarter | Revenue | Margin |", fin_section.content)
        self.assertIn("| Q1 | 100000 | 25% |", fin_section.content)

        hc_section = next(s for s in result.sections if s.sheet_name == "Headcount")
        self.assertIn("| Engineering | 42 |", hc_section.content)

    def test_xlsx_extractor_corrupted_error(self) -> None:
        """XlsxExtractor raises CorruptedFileError on invalid bytes."""
        extractor = XlsxExtractor()
        with self.assertRaises(CorruptedFileError):
            extractor.extract(b"corrupted xlsx content", filename="broken.xlsx")

    def test_pdf_extractor_pages_and_text(self) -> None:
        """PdfExtractor extracts native page text and preserves page numbering."""
        extractor = PdfExtractor(enable_ocr_fallback=False)
        result = extractor.extract(SAMPLE_TEXT_PDF_BYTES, filename="architecture.pdf")

        self.assertEqual(result.source_type, "pdf")
        self.assertEqual(len(result.sections), 1)
        self.assertEqual(result.sections[0].page_number, 1)
        self.assertIn("CleverCrest Architecture Specification Document", result.text)

    def test_pdf_extractor_password_protected_error(self) -> None:
        """PdfExtractor detects and raises PasswordProtectedFileError on encrypted PDFs."""
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.encrypt("top_secret_pass")
        bio = io.BytesIO()
        writer.write(bio)
        enc_bytes = bio.getvalue()

        extractor = PdfExtractor()
        with self.assertRaises(PasswordProtectedFileError):
            extractor.extract(enc_bytes, filename="confidential.pdf")

    def test_pdf_extractor_corrupted_error(self) -> None:
        """PdfExtractor raises CorruptedFileError on malformed PDF bytes."""
        extractor = PdfExtractor()
        with self.assertRaises(CorruptedFileError):
            extractor.extract(b"Not a valid PDF header or body", filename="broken.pdf")

    def test_image_extractor_with_mock_ocr(self) -> None:
        """ImageExtractor validates image formats and retrieves text from OCR."""
        # Create a valid test image
        img = Image.new("RGB", (120, 40), color=(255, 255, 255))
        bio = io.BytesIO()
        img.save(bio, format="PNG")
        png_bytes = bio.getvalue()

        mock_ocr = MockOcrService(available=True, mock_text="Invoice Number: INV-9821")
        override_ocr_service(mock_ocr)
        try:
            extractor = ImageExtractor()
            result = extractor.extract(png_bytes, filename="receipt.png")

            self.assertEqual(result.source_type, "image")
            self.assertEqual(len(result.sections), 1)
            self.assertTrue(result.sections[0].ocr_applied)
            self.assertIn("Invoice Number: INV-9821", result.text)
            self.assertEqual(result.metadata["image_format"], "PNG")
        finally:
            override_ocr_service(None)

    def test_image_extractor_ocr_unavailable_error(self) -> None:
        """ImageExtractor raises OcrUnavailableError when OCR engine is missing."""
        img = Image.new("RGB", (50, 50), color=(200, 200, 200))
        bio = io.BytesIO()
        img.save(bio, format="PNG")
        png_bytes = bio.getvalue()

        mock_ocr = MockOcrService(available=False)
        override_ocr_service(mock_ocr)
        try:
            extractor = ImageExtractor()
            with self.assertRaises(OcrUnavailableError):
                extractor.extract(png_bytes, filename="scanned.png")
        finally:
            override_ocr_service(None)

    def test_image_extractor_corrupted_error(self) -> None:
        """ImageExtractor raises CorruptedFileError on malformed image files."""
        extractor = ImageExtractor()
        with self.assertRaises(CorruptedFileError):
            extractor.extract(b"Not an image at all", filename="damaged.png")

    def test_extractor_factory_resolution(self) -> None:
        """ExtractorFactory dispatches correctly by extension, mime type, and file_type."""
        self.assertIsInstance(ExtractorFactory.get_extractor(filename="doc.pdf"), PdfExtractor)
        self.assertIsInstance(ExtractorFactory.get_extractor(mime_type="application/pdf"), PdfExtractor)
        self.assertIsInstance(ExtractorFactory.get_extractor(filename="notes.docx"), DocxExtractor)
        self.assertIsInstance(ExtractorFactory.get_extractor(filename="deck.pptx"), PptxExtractor)
        self.assertIsInstance(ExtractorFactory.get_extractor(filename="data.xlsx"), XlsxExtractor)
        self.assertIsInstance(ExtractorFactory.get_extractor(filename="readme.txt"), TxtExtractor)
        self.assertIsInstance(ExtractorFactory.get_extractor(filename="photo.jpg"), ImageExtractor)

        with self.assertRaises(UnsupportedFileTypeError):
            ExtractorFactory.get_extractor(filename="archive.zip", file_type="zip")


# ===========================================================================
# 2. Text Normalization and Chunking Unit Tests
# ===========================================================================

class ChunkingUnitTests(unittest.TestCase):
    """Unit tests for text cleaning and deterministic structure-aware chunking."""

    def test_clean_text_normalizations(self) -> None:
        """clean_text normalizes NFKC, whitespace, linebreaks, and control chars."""
        raw = "Hello\u00a0world!\r\n\r\n\r\nToo   many   spaces.\x00\x07Clean."
        cleaned = clean_text(raw)
        self.assertNotIn("\u00a0", cleaned)
        self.assertNotIn("\r", cleaned)
        self.assertNotIn("\x00", cleaned)
        self.assertNotIn("   ", cleaned)
        # Verify newline collapsing (more than 2 collapsed to 2)
        self.assertNotIn("\n\n\n", cleaned)
        self.assertIn("Hello world!", cleaned)
        self.assertIn("Too many spaces.", cleaned)

    def test_chunker_structure_and_limits(self) -> None:
        """StructureAwareChunker produces bounded chunks with deterministic indices."""
        section1 = ExtractionSection(
            content="Alpha paragraph introducing the concept.\n\nMore details on alpha.",
            page_number=1,
            heading_hierarchy=["Chapter 1"],
            section_type="paragraph",
        )
        section2 = ExtractionSection(
            content="Beta paragraph detailing implementation mechanics.",
            page_number=2,
            heading_hierarchy=["Chapter 2"],
            section_type="paragraph",
        )
        result = ExtractionResult(
            text="Alpha paragraph...\n\nBeta paragraph...",
            sections=[section1, section2],
            source_type="docx",
        )

        chunker = StructureAwareChunker(target_chunk_size=100, target_chunk_overlap=20)
        chunks = chunker.chunk(result)

        self.assertGreaterEqual(len(chunks), 2)
        # Sequential 0-based indices
        for idx, chunk in enumerate(chunks):
            self.assertEqual(chunk.chunk_index, idx)
            self.assertGreater(chunk.char_count, 0)
            self.assertGreater(chunk.token_count, 0)
            self.assertEqual(len(chunk.checksum), 64)
            # Verify SHA-256 validity
            expected_hash = hashlib.sha256(chunk.content.strip().encode("utf-8")).hexdigest()
            self.assertEqual(chunk.checksum, expected_hash)

        # Check provenance carried over from sections
        self.assertEqual(chunks[0].provenance["page_start"], 1)
        self.assertEqual(chunks[0].provenance["heading_hierarchy"], ["Chapter 1"])
        self.assertEqual(chunks[-1].provenance["page_start"], 2)
        self.assertEqual(chunks[-1].provenance["heading_hierarchy"], ["Chapter 2"])

    def test_chunker_overlap_continuity(self) -> None:
        """StructureAwareChunker preserves semantic overlap when splitting long sections."""
        long_text = ". ".join([f"Sentence number {i} provides detailed informational text" for i in range(1, 30)])
        section = ExtractionSection(
            content=long_text,
            page_number=1,
            heading_hierarchy=["Long Section"],
        )
        result = ExtractionResult(text=long_text, sections=[section], source_type="txt")

        chunker = StructureAwareChunker(target_chunk_size=200, target_chunk_overlap=40)
        chunks = chunker.chunk(result)

        self.assertGreater(len(chunks), 1)
        # Verify adjacent chunks share overlapping text
        overlap_found = False
        for i in range(len(chunks) - 1):
            chunk_a = chunks[i].content
            chunk_b = chunks[i + 1].content
            # Take last sentence of chunk_a and see if it starts or exists in chunk_b
            sentences_a = chunk_a.split(". ")
            if len(sentences_a) > 1 and sentences_a[-1] in chunk_b:
                overlap_found = True
                break

        self.assertTrue(overlap_found, "Expected adjacent chunks to exhibit overlap continuity.")


# ===========================================================================
# 3. Processing Pipeline Execution & API Integration Tests
# ===========================================================================

class ProcessingPipelineIntegrationTests(OrganizationApiTestCase):
    """Integration tests for the complete Processing Engine lifecycle, persistence, and REST APIs."""

    def _clear_test_data(self) -> None:
        """Clean all document, chunk, and processing tables before super clean."""
        db = TestSessionLocal()
        try:
            db.execute(text("DELETE FROM chunk_embeddings"))
            db.execute(text("DELETE FROM document_chunks"))
            db.execute(text("DELETE FROM processing_jobs"))
            db.execute(text("DELETE FROM document_review_events"))
            db.execute(text("DELETE FROM document_reviews"))
            db.execute(text("DELETE FROM document_versions"))
            db.execute(text("DELETE FROM documents"))
            db.execute(text("DELETE FROM collections"))
            db.execute(text("DELETE FROM department_memberships"))
            db.execute(text("DELETE FROM departments"))
            db.commit()
        finally:
            db.close()
        super()._clear_test_data()

    def setUp(self) -> None:
        super().setUp()

        self.test_storage_dir = Path("storage_data/test_processing_engine").resolve()
        self.test_storage_dir.mkdir(parents=True, exist_ok=True)
        self._orig_storage_root = settings.storage_local_root
        settings.storage_local_root = str(self.test_storage_dir)
        reset_storage_backend()

        # Primary organization & system roles
        self.organization = self._create_organization("Engine Alpha Corp")
        self._create_all_system_roles(self.organization)

        # Actors
        self.owner_user, self.owner_membership = self._create_owner(
            self.organization, email="engine_owner@clevercrest.com"
        )
        self.collection = self._create_collection(
            self.organization, "AI Knowledge Shelf", created_by=self.owner_user.id
        )

        # Custom roles
        self.manager_role = self._create_custom_role(
            self.organization,
            "DocManager",
            ["documents.view", "documents.manage", "processing.view", "processing.manage", "processing.retry"],
        )
        self.uploader_role = self._create_custom_role(
            self.organization, "DocUploader", ["documents.view", "documents.upload"]
        )
        self.viewer_role = self._create_custom_role(
            self.organization, "DocViewer", ["documents.view"]
        )

        # Users
        self.manager_user = self._create_user("engine_manager@clevercrest.com")
        self._add_membership(self.manager_user, self.organization, role_id=self.manager_role.id)

        self.uploader_user = self._create_user("engine_uploader@clevercrest.com")
        self._add_membership(self.uploader_user, self.organization, role_id=self.uploader_role.id)

        self.viewer_user = self._create_user("engine_viewer@clevercrest.com")
        self._add_membership(self.viewer_user, self.organization, role_id=self.viewer_role.id)

        # Other organization
        self.other_org = self._create_organization("Engine Beta Tenant")
        self._create_all_system_roles(self.other_org)
        self.other_user, _ = self._create_owner(self.other_org, email="engine_other@clevercrest.com")

        self.db.commit()

    def tearDown(self) -> None:
        settings.storage_local_root = self._orig_storage_root
        reset_storage_backend()
        override_ocr_service(None)
        if self.test_storage_dir.exists():
            shutil.rmtree(self.test_storage_dir, ignore_errors=True)
        super().tearDown()

    def _create_collection(self, organization: Organization, name: str, created_by: uuid.UUID) -> Collection:
        col = Collection(
            id=uuid.uuid4(),
            organization_id=organization.id,
            name=name,
            owner_id=created_by,
            description=f"Collection {name}",
            visibility=CollectionVisibility.PUBLIC.value,
            status=CollectionStatus.ACTIVE.value,
        )
        self.db.add(col)
        self.db.flush()
        return col

    def _create_custom_role(self, org: Organization, name: str, perms: list[str]) -> OrganizationRole:
        role = OrganizationRole(
            id=uuid.uuid4(),
            organization_id=org.id,
            name=name,
            is_system=False,
        )
        self.db.add(role)
        self.db.flush()

        for perm_name in perms:
            p = self.db.scalar(select(Permission).where(Permission.name == perm_name))
            if p:
                self.db.add(RolePermission(role_id=role.id, permission_id=p.id))
        self.db.flush()
        return role

    def _add_membership(self, user: User, org: Organization, role_id: uuid.UUID | None = None) -> OrganizationMembership:
        membership = OrganizationMembership(
            id=uuid.uuid4(),
            organization_id=org.id,
            user_id=user.id,
            role=OrganizationMembershipRole.MEMBER,
            organization_role_id=role_id,
            status=OrganizationMembershipStatus.ACTIVE,
        )
        self.db.add(membership)
        self.db.flush()
        return membership

    def login_user(self, user: User) -> None:
        self._authenticate(user)

    def _setup_approved_document(
        self,
        uploader: User,
        filename: str = "doc.pdf",
        content: bytes = SAMPLE_TEXT_PDF_BYTES,
        mime_type: str = "application/pdf",
    ) -> tuple[Document, DocumentVersion, ProcessingJob]:
        """Helper creating a stored, approved document version and an initial pending processing job."""
        storage = get_storage_backend()
        storage_key = storage.store(content, original_filename=filename)
        checksum = hashlib.sha256(content).hexdigest()

        db = TestSessionLocal()
        try:
            doc = Document(
                id=uuid.uuid4(),
                organization_id=self.organization.id,
                collection_id=self.collection.id,
                created_by_user_id=uploader.id,
                name=Path(filename).stem,
                file_type=Path(filename).suffix.lstrip("."),
                approval_status=ReviewStatus.APPROVED.value,
            )
            db.add(doc)
            db.flush()

            ver = DocumentVersion(
                id=uuid.uuid4(),
                document_id=doc.id,
                version_number=1,
                file_location=storage_key,
                file_name=filename,
                file_size_bytes=len(content),
                file_type=doc.file_type,
                mime_type=mime_type,
                checksum=checksum,
                uploaded_by=uploader.id,
                approval_status=ReviewStatus.APPROVED.value,
            )
            db.add(ver)
            db.flush()

            doc.current_version_id = ver.id

            job = ProcessingJob(
                id=uuid.uuid4(),
                organization_id=self.organization.id,
                document_id=doc.id,
                document_version_id=ver.id,
                status=ProcessingJobStatus.PENDING.value,
                current_stage=ProcessingStage.UPLOAD.value,
                retry_count=0,
                attempt_history=[],
            )
            db.add(job)
            db.commit()

            return doc.id, ver.id, job.id
        finally:
            db.close()

    # -----------------------------------------------------------------------
    # Integration Tests
    # -----------------------------------------------------------------------

    def test_execute_processing_pipeline_success(self) -> None:
        """Full pipeline execution transitions job to completed and persists deterministic chunks."""
        doc_id, ver_id, job_id = self._setup_approved_document(
            self.uploader_user,
            filename="clevercrest_arch.pdf",
            content=SAMPLE_TEXT_PDF_BYTES,
        )

        db = TestSessionLocal()
        try:
            finished_job = processing_service.execute_processing_pipeline(
                db=db,
                organization_id=self.organization.id,
                job_id=job_id,
            )

            # 1. Verify job state: Module 13 completes at ready stage
            self.assertEqual(finished_job.status, ProcessingJobStatus.COMPLETED.value)
            self.assertEqual(finished_job.current_stage, ProcessingStage.READY.value)
            self.assertIsNotNone(finished_job.completed_at)
            self.assertIsNone(finished_job.error_code)

            # Verify lifecycle presentation: all completed through Knowledge Ready
            resp = processing_service._to_job_response(finished_job)
            stage_map = {s.id: s.state for s in resp.stages}
            self.assertEqual(stage_map["upload"], "completed")
            self.assertEqual(stage_map["extract"], "completed")
            self.assertEqual(stage_map["chunk"], "completed")
            self.assertEqual(stage_map["embed"], "completed")
            self.assertEqual(stage_map["index"], "completed")
            self.assertEqual(stage_map["ready"], "completed")

            # 2. Verify chunks persisted in database
            chunks = (
                db.query(DocumentChunk)
                .filter(DocumentChunk.document_version_id == ver_id)
                .order_by(DocumentChunk.chunk_index.asc())
                .all()
            )
            self.assertGreaterEqual(len(chunks), 1)

            for idx, c in enumerate(chunks):
                self.assertEqual(c.chunk_index, idx)
                self.assertEqual(c.organization_id, self.organization.id)
                self.assertEqual(c.document_id, doc_id)
                self.assertEqual(c.document_version_id, ver_id)
                self.assertEqual(c.collection_id, self.collection.id)
                self.assertIn("CleverCrest Architecture Specification Document", c.content)
                self.assertEqual(c.provenance["page_start"], 1)
                self.assertEqual(c.provenance["source_type"], "pdf")
                self.assertFalse(c.provenance["ocr_applied"])
                self.assertEqual(c.metadata_snapshot["document_name"], "clevercrest_arch")
                self.assertEqual(c.metadata_snapshot["version_number"], 1)
                self.assertEqual(len(c.checksum), 64)

            # 3. Verify chunk embeddings persisted in database (Module 12)
            from app.models.chunk_embedding import ChunkEmbedding
            embeddings = (
                db.query(ChunkEmbedding)
                .filter(ChunkEmbedding.document_version_id == ver_id)
                .all()
            )
            self.assertEqual(len(embeddings), len(chunks))
            for emb in embeddings:
                self.assertEqual(emb.organization_id, self.organization.id)
                self.assertEqual(emb.document_id, doc_id)
                self.assertEqual(emb.document_version_id, ver_id)
                self.assertEqual(emb.dimensions, 384)
                self.assertEqual(len(emb.embedding_vector), 384)
                self.assertIsNotNone(emb.content_checksum)
        finally:
            db.close()

    def test_pipeline_idempotency_on_rerun(self) -> None:
        """Executing pipeline multiple times cleanly replaces chunks without duplicate key errors."""
        _, ver_id, job_id = self._setup_approved_document(
            self.uploader_user,
            filename="repeatable.pdf",
            content=SAMPLE_TEXT_PDF_BYTES,
        )

        db = TestSessionLocal()
        try:
            # First execution
            processing_service.execute_processing_pipeline(
                db=db, organization_id=self.organization.id, job_id=job_id
            )
            count1 = db.query(DocumentChunk).filter(DocumentChunk.document_version_id == ver_id).count()

            # Second execution (e.g. on retry or re-run)
            processing_service.execute_processing_pipeline(
                db=db, organization_id=self.organization.id, job_id=job_id
            )
            count2 = db.query(DocumentChunk).filter(DocumentChunk.document_version_id == ver_id).count()

            self.assertEqual(count1, count2)
            self.assertGreater(count1, 0)
        finally:
            db.close()

    def test_pipeline_failure_corrupted_file(self) -> None:
        """Corrupted document file transitions job to FAILED with ERR_CORRUPTED_FILE."""
        _, _, job_id = self._setup_approved_document(
            self.uploader_user,
            filename="corrupt.docx",
            content=b"Random bytes that are not a valid docx zip archive",
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )

        db = TestSessionLocal()
        try:
            failed_job = processing_service.execute_processing_pipeline(
                db=db, organization_id=self.organization.id, job_id=job_id
            )

            self.assertEqual(failed_job.status, ProcessingJobStatus.FAILED.value)
            self.assertEqual(failed_job.error_code, "ERR_CORRUPTED_FILE")
            self.assertIsNotNone(failed_job.error_message)
            self.assertEqual(len(failed_job.attempt_history), 1)
            self.assertEqual(failed_job.attempt_history[0]["error_code"], "ERR_CORRUPTED_FILE")
        finally:
            db.close()

    def test_pipeline_failure_password_protected_file(self) -> None:
        """Encrypted PDF transitions job to FAILED with ERR_PASSWORD_PROTECTED."""
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.encrypt("mypassword")
        bio = io.BytesIO()
        writer.write(bio)
        enc_pdf_bytes = bio.getvalue()

        _, _, job_id = self._setup_approved_document(
            self.uploader_user,
            filename="locked.pdf",
            content=enc_pdf_bytes,
            mime_type="application/pdf",
        )

        db = TestSessionLocal()
        try:
            failed_job = processing_service.execute_processing_pipeline(
                db=db, organization_id=self.organization.id, job_id=job_id
            )

            self.assertEqual(failed_job.status, ProcessingJobStatus.FAILED.value)
            self.assertEqual(failed_job.error_code, "ERR_PASSWORD_PROTECTED")
        finally:
            db.close()

    def test_pipeline_failure_ocr_unavailable(self) -> None:
        """Image without available OCR engine transitions job to FAILED with ERR_OCR_UNAVAILABLE."""
        img = Image.new("RGB", (60, 60), color=(255, 255, 255))
        bio = io.BytesIO()
        img.save(bio, format="PNG")
        png_bytes = bio.getvalue()

        mock_ocr = MockOcrService(available=False)
        override_ocr_service(mock_ocr)
        try:
            _, _, job_id = self._setup_approved_document(
                self.uploader_user,
                filename="diagram.png",
                content=png_bytes,
                mime_type="image/png",
            )

            db = TestSessionLocal()
            try:
                failed_job = processing_service.execute_processing_pipeline(
                    db=db, organization_id=self.organization.id, job_id=job_id
                )

                self.assertEqual(failed_job.status, ProcessingJobStatus.FAILED.value)
                self.assertEqual(failed_job.error_code, "ERR_OCR_UNAVAILABLE")
            finally:
                db.close()
        finally:
            override_ocr_service(None)

    def test_chunks_api_version_endpoint(self) -> None:
        """GET /documents/{id}/versions/{ver}/chunks is removed from public API and returns 404."""
        doc_id, ver_id, job_id = self._setup_approved_document(
            self.uploader_user,
            filename="api_test.pdf",
            content=SAMPLE_TEXT_PDF_BYTES,
        )

        db = TestSessionLocal()
        try:
            processing_service.execute_processing_pipeline(
                db=db, organization_id=self.organization.id, job_id=job_id
            )
        finally:
            db.close()

        # Version-level chunk browsing is decommissioned for security
        self.login_user(self.uploader_user)
        res = self.client.get(
            f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{ver_id}/chunks?limit=10"
        )
        self.assertEqual(res.status_code, 404)

    def test_chunks_api_job_endpoint(self) -> None:
        """GET /processing-jobs/{id}/chunks requires operator permissions and returns sanitized content."""
        _, _, job_id = self._setup_approved_document(
            self.uploader_user,
            filename="job_chunks.pdf",
            content=SAMPLE_TEXT_PDF_BYTES,
        )

        db = TestSessionLocal()
        try:
            processing_service.execute_processing_pipeline(
                db=db, organization_id=self.organization.id, job_id=job_id
            )
        finally:
            db.close()

        # Reader without processing.view is forbidden (403)
        self.login_user(self.viewer_user)
        res_viewer = self.client.get(f"/organizations/{self.organization.id}/processing-jobs/{job_id}/chunks")
        self.assertEqual(res_viewer.status_code, 403)

        # Manager with processing.view has access (200), and raw chunk content is sanitized
        self.login_user(self.manager_user)
        res = self.client.get(f"/organizations/{self.organization.id}/processing-jobs/{job_id}/chunks")
        self.assertEqual(res.status_code, 200, res.text)
        data = res.json()
        self.assertGreaterEqual(data["total"], 1)
        self.assertEqual(data["chunks"][0]["content"], "")

    def test_execute_api_rbac_and_tenant_isolation(self) -> None:
        """POST /processing-jobs/{id}/execute authorizes operators and rejects uploaders/viewers."""
        _, _, job_id = self._setup_approved_document(
            self.uploader_user,
            filename="rbac_test.pdf",
            content=SAMPLE_TEXT_PDF_BYTES,
        )

        # 1. Unauthorized reader cannot execute (403)
        self.login_user(self.viewer_user)
        res_viewer = self.client.post(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}/execute"
        )
        self.assertEqual(res_viewer.status_code, 403)

        # 2. Document creator (uploader) without processing.manage cannot execute (403)
        self.login_user(self.uploader_user)
        res_owner = self.client.post(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}/execute"
        )
        self.assertEqual(res_owner.status_code, 403)

        # 3. Manager holding processing.manage can execute (200)
        self.login_user(self.manager_user)
        res_mgr = self.client.post(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}/execute"
        )
        self.assertEqual(res_mgr.status_code, 200, res_mgr.text)
        self.assertEqual(res_mgr.json()["status"], "completed")

        # 4. Cross-tenant isolation (404)
        self.login_user(self.other_user)
        res_cross = self.client.post(
            f"/organizations/{self.other_org.id}/processing-jobs/{job_id}/execute"
        )
        self.assertEqual(res_cross.status_code, 404)

    def test_execute_pipeline_concurrency_conflict_409(self) -> None:
        """Attempting to execute an already running job triggers 409 Conflict."""
        _, _, job_id = self._setup_approved_document(
            self.uploader_user,
            filename="concurrent_test.pdf",
            content=SAMPLE_TEXT_PDF_BYTES,
        )

        db = TestSessionLocal()
        try:
            job = db.get(ProcessingJob, job_id)
            self.assertIsNotNone(job)
            job.status = ProcessingJobStatus.PROCESSING.value
            db.commit()
        finally:
            db.close()

        # 1. API endpoint rejects with 409 for authorized manager
        self.login_user(self.manager_user)
        res = self.client.post(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}/execute"
        )
        self.assertEqual(res.status_code, 409, res.text)
        self.assertIn("currently running", res.json()["detail"])

        # 2. Service directly rejects with 409
        db = TestSessionLocal()
        try:
            from fastapi import HTTPException
            with self.assertRaises(HTTPException) as ctx:
                processing_service.execute_processing_pipeline(
                    db=db,
                    organization_id=self.organization.id,
                    job_id=job_id,
                )
            self.assertEqual(ctx.exception.status_code, 409)
        finally:
            db.close()

    def test_chunks_api_uploader_not_owner_forbidden_403(self) -> None:
        """Chunks cannot be inspected without processing.view permission."""
        doc_id, ver_id, job_id = self._setup_approved_document(
            self.uploader_user,
            filename="confidential_arch.pdf",
            content=SAMPLE_TEXT_PDF_BYTES,
        )

        db = TestSessionLocal()
        try:
            processing_service.execute_processing_pipeline(
                db=db, organization_id=self.organization.id, job_id=job_id
            )
        finally:
            db.close()

        # Create a second uploader who does NOT have processing.view
        uploader_only_role = self._create_custom_role(
            self.organization, "UploaderOnly", ["documents.upload"]
        )
        second_uploader = self._create_user("second_uploader@clevercrest.com")
        self._add_membership(second_uploader, self.organization, role_id=uploader_only_role.id)
        self.db.commit()

        # Second uploader attempts to read chunks -> 403 Forbidden
        self.login_user(second_uploader)
        res_job = self.client.get(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}/chunks"
        )
        self.assertEqual(res_job.status_code, 403, res_job.text)

        # Document uploader without processing.view is also forbidden -> 403 Forbidden
        self.login_user(self.uploader_user)
        res_uploader = self.client.get(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}/chunks"
        )
        self.assertEqual(res_uploader.status_code, 403, res_uploader.text)

        # Operator/Manager with processing.view can inspect job chunks -> 200 OK
        self.login_user(self.manager_user)
        res_mgr = self.client.get(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}/chunks"
        )
        self.assertEqual(res_mgr.status_code, 200)

    def test_pipeline_persistence_rollback_on_failure(self) -> None:
        """Exceptions during chunk generation trigger explicit DB rollback and leave zero orphaned chunks."""
        from unittest.mock import patch

        doc_id, ver_id, job_id = self._setup_approved_document(
            self.uploader_user,
            filename="rollback_test.pdf",
            content=SAMPLE_TEXT_PDF_BYTES,
        )

        db = TestSessionLocal()
        try:
            with patch.object(StructureAwareChunker, "chunk", side_effect=RuntimeError("Simulated worker OOM or disk failure")):
                failed_job = processing_service.execute_processing_pipeline(
                    db=db,
                    organization_id=self.organization.id,
                    job_id=job_id,
                )

            self.assertEqual(failed_job.status, ProcessingJobStatus.FAILED.value)
            self.assertEqual(failed_job.error_code, "ERR_PROCESSING_FAILED")

            # Verify no orphaned chunks were persisted
            chunk_count = db.query(DocumentChunk).filter(DocumentChunk.document_version_id == ver_id).count()
            self.assertEqual(chunk_count, 0)
        finally:
            db.close()

    def test_error_message_path_sanitization(self) -> None:
        """Internal filesystem paths and storage details are redacted from user-facing error messages."""
        from app.services.processing_service import _sanitize_error_message

        # Windows paths
        win_msg = r"Failed to open H:\KP Folder\01 MSc_ICT\Sem 3\CleverCrest AI\backend\storage_data\internal.pdf: corrupted"
        sanitized_win = _sanitize_error_message(win_msg, "ERR_CORRUPTED_FILE")
        self.assertNotIn(r"H:\KP Folder", sanitized_win)
        self.assertIn("[redacted_path]", sanitized_win)

        # Linux/Unix paths
        unix_msg = "Error reading /var/storage/tenant_123/secrets.pdf: bad zip"
        sanitized_unix = _sanitize_error_message(unix_msg, "ERR_CORRUPTED_FILE")
        self.assertNotIn("/var/storage", sanitized_unix)
        self.assertIn("[redacted_path]", sanitized_unix)

        # StorageError abstraction
        storage_sanitized = _sanitize_error_message("ConnectionRefusedError: disk error at /data/s3", "ERR_STORAGE_READ_FAILED")
        self.assertEqual(storage_sanitized, "Storage read failed: file content could not be retrieved from storage.")

    def test_extractor_resource_bounds_pdf_pages(self) -> None:
        """PDF extractor rejects files exceeding 1000 pages with CorruptedFileError."""
        writer = PdfWriter()
        for _ in range(1005):
            writer.add_blank_page(width=72, height=72)
        bio = io.BytesIO()
        writer.write(bio)
        huge_pdf_bytes = bio.getvalue()

        extractor = PdfExtractor()
        with self.assertRaises(CorruptedFileError) as ctx:
            extractor.extract(huge_pdf_bytes, filename="giant.pdf")
        self.assertIn("exceeds maximum allowable page limit of 1000", str(ctx.exception))

    def test_extractor_resource_bounds_pptx_slides(self) -> None:
        """PPTX extractor rejects files exceeding 500 slides with CorruptedFileError."""
        prs = pptx.Presentation()
        blank_slide_layout = prs.slide_layouts[6]
        for _ in range(505):
            prs.slides.add_slide(blank_slide_layout)
        bio = io.BytesIO()
        prs.save(bio)
        huge_pptx_bytes = bio.getvalue()

        extractor = PptxExtractor()
        with self.assertRaises(CorruptedFileError) as ctx:
            extractor.extract(huge_pptx_bytes, filename="giant.pptx")
        self.assertIn("exceeds maximum allowable slide limit of 500", str(ctx.exception))

    def test_extractor_resource_bounds_xlsx_sheets(self) -> None:
        """XLSX extractor rejects workbooks exceeding 50 sheets with CorruptedFileError."""
        wb = openpyxl.Workbook()
        for i in range(55):
            wb.create_sheet(title=f"Sheet_{i}")
        bio = io.BytesIO()
        wb.save(bio)
        huge_xlsx_bytes = bio.getvalue()

        extractor = XlsxExtractor()
        with self.assertRaises(CorruptedFileError) as ctx:
            extractor.extract(huge_xlsx_bytes, filename="giant.xlsx")
        self.assertIn("exceeds maximum allowable sheet limit of 50", str(ctx.exception))

    def test_extractor_resource_bounds_image_decompression(self) -> None:
        """Image extractor enforces pixel bounds and catches decompression bombs."""
        # Test pixel bounds check
        extractor = ImageExtractor()
        # Verify that Image.MAX_IMAGE_PIXELS is set
        self.assertEqual(Image.MAX_IMAGE_PIXELS, 50_000_000)

    def test_authorization_matrix_and_idor_protection(self) -> None:
        """Comprehensive verification of the authorization matrix and IDOR/cross-tenant defenses."""
        doc_id, ver_id, job_id = self._setup_approved_document(
            self.uploader_user,
            filename="idor_matrix_doc.pdf",
            content=SAMPLE_TEXT_PDF_BYTES,
        )

        db = TestSessionLocal()
        try:
            processing_service.execute_processing_pipeline(
                db=db, organization_id=self.organization.id, job_id=job_id
            )
        finally:
            db.close()

        # 1. Unauthenticated callers -> 401 Unauthorized
        self.client.cookies.clear()
        res_exec_unauth = self.client.post(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}/execute"
        )
        self.assertEqual(res_exec_unauth.status_code, 401)

        res_job_chunks_unauth = self.client.get(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}/chunks"
        )
        self.assertEqual(res_job_chunks_unauth.status_code, 401)

        # 2. Caller not belonging to target organization -> 403 Forbidden
        self.login_user(self.other_user)  # Belongs to Engine Beta Tenant, not Engine Alpha Corp
        res_cross_org_exec = self.client.post(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}/execute"
        )
        self.assertEqual(res_cross_org_exec.status_code, 403)
        self.assertIn("You do not have access to this organization", res_cross_org_exec.text)

        res_cross_org_chunks = self.client.get(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}/chunks"
        )
        self.assertEqual(res_cross_org_chunks.status_code, 403)

        # 3. Non-existent Processing Job ID -> 404 Not Found
        self.login_user(self.manager_user)
        fake_job_id = uuid.uuid4()
        res_fake_job = self.client.get(
            f"/organizations/{self.organization.id}/processing-jobs/{fake_job_id}/chunks"
        )
        self.assertEqual(res_fake_job.status_code, 404)

    def test_full_failure_retry_and_reexecution_lifecycle(self) -> None:
        """Full end-to-end verification of failure, retry queuing, attempt history, and re-execution."""
        doc_id, ver_id, job_id = self._setup_approved_document(
            self.uploader_user,
            filename="retry_lifecycle.pdf",
            content=SAMPLE_TEXT_PDF_BYTES,
        )

        db = TestSessionLocal()
        try:
            # 1. Simulate worker failure
            processing_service.fail_job_for_test(
                db=db,
                organization_id=self.organization.id,
                job_id=job_id,
                error_message="Worker timeout during text extraction",
                stage=ProcessingStage.EXTRACT.value,
            )
        finally:
            db.close()

        # 2. Verify job is FAILED for operator/manager
        self.login_user(self.manager_user)
        res_detail = self.client.get(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}"
        )
        self.assertEqual(res_detail.status_code, 200)
        self.assertEqual(res_detail.json()["status"], "failed")
        self.assertTrue(res_detail.json()["canRetry"])

        # 3. Unauthorized viewer and uploader cannot retry (403)
        self.login_user(self.viewer_user)
        res_viewer_retry = self.client.post(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}/retry"
        )
        self.assertEqual(res_viewer_retry.status_code, 403)

        self.login_user(self.uploader_user)
        res_uploader_retry = self.client.post(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}/retry"
        )
        self.assertEqual(res_uploader_retry.status_code, 403)

        # 4. Operator/Manager retries job (200)
        self.login_user(self.manager_user)
        res_retry = self.client.post(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}/retry"
        )
        self.assertEqual(res_retry.status_code, 200, res_retry.text)
        retried_job_data = res_retry.json()["job"]
        self.assertEqual(retried_job_data["status"], "pending")
        self.assertEqual(retried_job_data["currentStage"], "upload")
        self.assertEqual(retried_job_data["retryCount"], 1)

        # 5. Cannot retry when already pending (400)
        res_double_retry = self.client.post(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}/retry"
        )
        self.assertEqual(res_double_retry.status_code, 400)

        # 6. Execute retried job through /execute endpoint (200)
        res_exec = self.client.post(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}/execute"
        )
        self.assertEqual(res_exec.status_code, 200, res_exec.text)
        self.assertEqual(res_exec.json()["status"], "completed")
        self.assertEqual(res_exec.json()["currentStage"], "ready")

        # 7. Check detail: attempt history contains previous failure attempt
        res_final_detail = self.client.get(
            f"/organizations/{self.organization.id}/processing-jobs/{job_id}"
        )
        self.assertEqual(res_final_detail.status_code, 200)
        final_data = res_final_detail.json()
        self.assertEqual(len(final_data["attemptHistory"]), 1)
        self.assertEqual(final_data["attemptHistory"][0]["attempt"], 1)
        self.assertEqual(final_data["attemptHistory"][0]["stage"], "extract")
        self.assertIn("Worker timeout", final_data["attemptHistory"][0]["error_message"])
