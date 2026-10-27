"""Text normalization and cleaning utilities for CleverCrest AI (Module 11).

Normalizes unicode, standardizes whitespace, strips non-printable control characters,
and harmonizes line breaks without stripping structural formatting.
"""

import re
import unicodedata


def clean_text(text: str) -> str:
    """Normalize and sanitize extracted text."""
    if not text:
        return ""

    # 1. Unicode normalization (NFKC decomposes compatibility chars and harmonizes glyphs)
    normalized = unicodedata.normalize("NFKC", text)

    # 2. Replace non-breaking spaces, zero-width spaces, and soft hyphens
    normalized = normalized.replace("\u00a0", " ")
    normalized = normalized.replace("\u200b", "")
    normalized = normalized.replace("\ufeff", "")
    normalized = normalized.replace("\xad", "")

    # 3. Normalize newlines to \n
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")

    # 4. Strip non-printable control characters (keep \n and \t)
    cleaned_chars = []
    for char in normalized:
        code = ord(char)
        if code in (9, 10) or (code >= 32 and code != 127):
            cleaned_chars.append(char)
        else:
            cleaned_chars.append(" ")
    normalized = "".join(cleaned_chars)

    # 5. Clean whitespace within lines (preserve indentation or tabs)
    lines = normalized.split("\n")
    cleaned_lines = []
    for line in lines:
        # Collapse multiple internal spaces while preserving basic structure
        stripped_line = re.sub(r"[ \t]+", " ", line).strip()
        cleaned_lines.append(stripped_line)

    normalized = "\n".join(cleaned_lines)

    # 6. Collapse excessive blank lines (more than 2 consecutive newlines to 2)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)

    return normalized.strip()
