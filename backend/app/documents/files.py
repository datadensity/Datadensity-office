"""Upload validation (plan §5.1): PDF, JPEG and PNG only, checked by content.

The browser's declared type and the file extension are ignored; the first
bytes decide. A file is accepted only if it is one of the three formats the
document reader can read.
"""

import hashlib
import re
import unicodedata
from dataclasses import dataclass

from app.core.errors import DomainValidationError

PDF = "application/pdf"
PNG = "image/png"
JPEG = "image/jpeg"

EXTENSIONS = {PDF: ".pdf", PNG: ".png", JPEG: ".jpg"}
# The AI API's per-image limit; PDFs may be larger (up to the configured maximum).
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_NAME_LENGTH = 150

_UNSAFE = re.compile(r"[\x00-\x1f\x7f/\\:*?\"<>|]+")


def sniff_mime_type(content: bytes) -> str | None:
    if content.startswith(b"%PDF-"):
        return PDF
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return PNG
    if content.startswith(b"\xff\xd8\xff"):
        return JPEG
    return None


def safe_file_name(name: str | None, mime_type: str) -> str:
    """A display name without path parts or control characters, with the right
    extension. 'C:\\scans\\bill.PDF' -> 'bill.PDF'; '' -> 'document.pdf'."""
    base = re.split(r"[/\\]", name or "")[-1]
    base = unicodedata.normalize("NFC", _UNSAFE.sub(" ", base)).strip(" .")
    allowed = {EXTENSIONS[mime_type], *((".jpeg",) if mime_type == JPEG else ())}
    stem, dot, suffix = base.rpartition(".")
    if not (dot and f".{suffix.lower()}" in allowed):
        stem, suffix = base, EXTENSIONS[mime_type][1:]
    stem = (stem or "document")[: MAX_NAME_LENGTH - len(suffix) - 1].strip() or "document"
    return f"{stem}.{suffix}"


@dataclass(frozen=True)
class CheckedFile:
    content: bytes
    file_name: str
    mime_type: str
    size_bytes: int
    sha256: str


def check_upload(content: bytes, file_name: str | None, *, max_bytes: int) -> CheckedFile:
    """Raises DomainValidationError (422) with a reason a person can act on."""
    size = len(content)
    if size == 0:
        raise DomainValidationError("The file is empty.")
    if size > max_bytes:
        raise DomainValidationError(
            f"The file is larger than {max_bytes // (1024 * 1024)} MB.",
            details={"max_bytes": max_bytes},
        )
    mime_type = sniff_mime_type(content)
    if mime_type is None:
        raise DomainValidationError("Upload a PDF, JPEG or PNG file.")
    if mime_type != PDF and size > MAX_IMAGE_BYTES:
        raise DomainValidationError(
            "Images can be at most 5 MB. Use a smaller photo, or a PDF.",
            details={"max_bytes": MAX_IMAGE_BYTES},
        )
    return CheckedFile(
        content=content,
        file_name=safe_file_name(file_name, mime_type),
        mime_type=mime_type,
        size_bytes=size,
        sha256=hashlib.sha256(content).hexdigest(),
    )
