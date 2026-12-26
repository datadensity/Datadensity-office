"""The text layer of a PDF, for the mail memory (D-056). No AI and no OCR: a
scanned PDF or a photo has no text here, and is found through what the document
reader read from it instead (mail_facts)."""

import io
import logging

from pypdf import PdfReader

logger = logging.getLogger(__name__)

MAX_PAGES = 30
MAX_CHARS = 60_000


def pdf_text(content: bytes) -> str:
    """Up to MAX_PAGES pages of text; "" for an unreadable, encrypted or image-only PDF."""
    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted:
            return ""
        parts: list[str] = []
        size = 0
        for page in reader.pages[:MAX_PAGES]:
            text = page.extract_text() or ""
            parts.append(text)
            size += len(text)
            if size >= MAX_CHARS:
                break
        return "\n\n".join(parts)[:MAX_CHARS]
    except Exception:  # a damaged PDF from a stranger can break the parser in many ways
        logger.info("pdf text unreadable")
        return ""
