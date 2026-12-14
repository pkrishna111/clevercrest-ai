"""Deterministic Structure-Aware Document Chunker for CleverCrest AI (Module 11).

Breaks extracted document content into semantically coherent, structure-aware chunks
bounded by configurable target sizes and overlaps, preserving rich structural provenance
(page, slide, sheet, rows, heading hierarchy) and calculating deterministic SHA-256 hashes.
"""

import logging
import re
from typing import Any

from app.core.config import settings
from app.services.chunking.models import ChunkData
from app.services.chunking.text_cleaner import clean_text
from app.services.extraction.models import ExtractionResult, ExtractionSection

logger = logging.getLogger(__name__)


def _split_into_sentences(text: str) -> list[str]:
    """Split text into sentences using common punctuation boundaries."""
    # Split on periods, question marks, exclamation marks followed by whitespace or quotes
    raw_sentences = re.split(r"(?<=[.!?])\s+", text)
    return [s.strip() for s in raw_sentences if s.strip()]


class StructureAwareChunker:
    """Structure-aware chunker that respects document boundaries, headings, and paragraphs."""

    def __init__(
        self,
        target_chunk_size: int | None = None,
        target_chunk_overlap: int | None = None,
        max_chunk_size: int | None = None,
    ):
        self.target_chunk_size = target_chunk_size or settings.chunk_target_size
        self.target_chunk_overlap = target_chunk_overlap or settings.chunk_target_overlap
        self.max_chunk_size = max_chunk_size or settings.chunk_max_size

    def _chunk_single_section_text(self, text: str) -> list[str]:
        """Split a long text block into overlapping sub-chunks respecting paragraph and sentence boundaries."""
        if len(text) <= self.target_chunk_size:
            return [text]

        # 1. Split into paragraphs
        paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
        chunks: list[str] = []
        current_chunk_parts: list[str] = []
        current_length = 0

        for para in paragraphs:
            # If paragraph itself is too large, split by sentences
            if len(para) > self.target_chunk_size:
                sentences = _split_into_sentences(para)
                for sentence in sentences:
                    # If even sentence exceeds max_chunk_size, split by words
                    if len(sentence) > self.max_chunk_size:
                        words = sentence.split(" ")
                        temp_word_parts: list[str] = []
                        temp_len = 0
                        for w in words:
                            if temp_len + len(w) + 1 > self.target_chunk_size and temp_word_parts:
                                chunk_str = " ".join(temp_word_parts).strip()
                                chunks.append(chunk_str)
                                # Keep overlap words
                                overlap_words = []
                                o_len = 0
                                for ow in reversed(temp_word_parts):
                                    if o_len + len(ow) + 1 <= self.target_chunk_overlap:
                                        overlap_words.insert(0, ow)
                                        o_len += len(ow) + 1
                                    else:
                                        break
                                temp_word_parts = list(overlap_words)
                                temp_len = sum(len(x) + 1 for x in temp_word_parts)

                            temp_word_parts.append(w)
                            temp_len += len(w) + 1

                        if temp_word_parts:
                            chunks.append(" ".join(temp_word_parts).strip())

                    elif current_length + len(sentence) + 1 > self.target_chunk_size and current_chunk_parts:
                        # Flush current chunk
                        chunk_str = " ".join(current_chunk_parts).strip()
                        chunks.append(chunk_str)

                        # Compute overlap from trailing sentences
                        overlap_parts: list[str] = []
                        overlap_len = 0
                        for part in reversed(current_chunk_parts):
                            if overlap_len + len(part) + 1 <= self.target_chunk_overlap:
                                overlap_parts.insert(0, part)
                                overlap_len += len(part) + 1
                            else:
                                break
                        # If no sentence fit within strict length, keep the last sentence as minimal semantic overlap
                        if not overlap_parts and self.target_chunk_overlap > 0 and current_chunk_parts:
                            overlap_parts = [current_chunk_parts[-1]]
                        current_chunk_parts = list(overlap_parts)
                        current_chunk_parts.append(sentence)
                        current_length = sum(len(p) + 1 for p in current_chunk_parts)
                    else:
                        current_chunk_parts.append(sentence)
                        current_length += len(sentence) + 1
            else:
                if current_length + len(para) + 2 > self.target_chunk_size and current_chunk_parts:
                    chunk_str = "\n\n".join(current_chunk_parts).strip()
                    chunks.append(chunk_str)

                    # Overlap from the last paragraph part
                    last_part = current_chunk_parts[-1]
                    if len(last_part) <= self.target_chunk_overlap:
                        current_chunk_parts = [last_part, para]
                        current_length = len(last_part) + len(para) + 2
                    else:
                        # Take trailing sentence from last part
                        trailing_sentences = _split_into_sentences(last_part)
                        overlap_s = trailing_sentences[-1] if trailing_sentences else ""
                        if len(overlap_s) <= self.target_chunk_overlap and overlap_s:
                            current_chunk_parts = [overlap_s, para]
                            current_length = len(overlap_s) + len(para) + 2
                        else:
                            current_chunk_parts = [para]
                            current_length = len(para)
                else:
                    current_chunk_parts.append(para)
                    current_length += len(para) + 2

        if current_chunk_parts:
            final_str = "\n\n".join(current_chunk_parts).strip()
            if final_str and (not chunks or chunks[-1] != final_str):
                chunks.append(final_str)

        return chunks if chunks else [text]

    def chunk(self, result: ExtractionResult) -> list[ChunkData]:
        """Convert an ExtractionResult into an ordered, deterministic sequence of ChunkData instances."""
        chunks: list[ChunkData] = []
        chunk_idx = 0

        # Case 1: Result has structured sections (standard for PDF, DOCX, PPTX, XLSX, TXT)
        if result.sections:
            for section in result.sections:
                cleaned_content = clean_text(section.content)
                if not cleaned_content:
                    continue

                section_chunks = self._chunk_single_section_text(cleaned_content)
                for part in section_chunks:
                    clean_part = clean_text(part)
                    if not clean_part:
                        continue

                    provenance = section.to_provenance(source_type=result.source_type)
                    chunk_obj = ChunkData.create(
                        chunk_index=chunk_idx,
                        content=clean_part,
                        provenance=provenance,
                    )
                    chunks.append(chunk_obj)
                    chunk_idx += 1

        # Case 2: Result has text without explicit sections
        else:
            cleaned_text = clean_text(result.text)
            if cleaned_text:
                raw_chunks = self._chunk_single_section_text(cleaned_text)
                for part in raw_chunks:
                    clean_part = clean_text(part)
                    if not clean_part:
                        continue
                    provenance = {
                        "source_type": result.source_type,
                        "page_start": None,
                        "page_end": None,
                        "slide_number": None,
                        "sheet_name": None,
                        "row_start": None,
                        "row_end": None,
                        "heading_hierarchy": [],
                        "ocr_applied": False,
                        "section_type": "text",
                    }
                    chunk_obj = ChunkData.create(
                        chunk_index=chunk_idx,
                        content=clean_part,
                        provenance=provenance,
                    )
                    chunks.append(chunk_obj)
                    chunk_idx += 1

        return chunks
