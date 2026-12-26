"""The text of a file for the company memory (D-058): PDF, Word, Excel and plain
text. No AI and no OCR. Office files are zips of XML; only their text is taken,
with limits, because the files come from strangers."""

import html
import io
import logging
import re
import zipfile

from app.integrations.pdf_text import MAX_CHARS, pdf_text

logger = logging.getLogger(__name__)

TEXT_SUFFIXES = (".txt", ".csv", ".md", ".eml", ".ics")
READABLE_SUFFIXES = (".pdf", ".docx", ".xlsx", *TEXT_SUFFIXES)
MAX_UNZIPPED = 20 * 1024 * 1024  # one part of an office file

_BREAKS = re.compile(r"</w:p>|<w:br\b[^>]*/?>|</w:tr>|</si>|</row>")
_CELLS = re.compile(r"<w:tab\b[^>]*/?>|</w:tc>|</c>")
_TAGS = re.compile(r"<[^>]+>")


def readable(file_name: str, mime_type: str = "") -> bool:
    return mime_type == "application/pdf" or file_name.lower().endswith(READABLE_SUFFIXES)


def file_text(content: bytes, file_name: str, mime_type: str = "") -> str:
    """Up to MAX_CHARS of text; "" when the file has none that can be read."""
    name = file_name.lower()
    if mime_type == "application/pdf" or name.endswith(".pdf"):
        return pdf_text(content)
    try:
        if name.endswith(".docx"):
            return _office(content, ("word/document.xml",))
        if name.endswith(".xlsx"):
            return _spreadsheet(content)
        if name.endswith(TEXT_SUFFIXES):
            return content[: MAX_CHARS * 4].decode("utf-8", "replace")[:MAX_CHARS]
    except Exception:  # a damaged file from a stranger can break in many ways
        logger.info("file text unreadable")
    return ""


def _part(archive: zipfile.ZipFile, name: str) -> str:
    if archive.getinfo(name).file_size > MAX_UNZIPPED:
        return ""
    with archive.open(name) as part:
        return part.read(MAX_UNZIPPED).decode("utf-8", "replace")


def _plain(xml: str) -> str:
    return html.unescape(_TAGS.sub("", _CELLS.sub("\t", _BREAKS.sub("\n", xml))))


def _office(content: bytes, parts: tuple[str, ...]) -> str:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return "\n".join(_plain(_part(archive, p)) for p in parts)[:MAX_CHARS]


_CELL = re.compile(r"<c\b([^>]*?)(?:/>|>(.*?)</c>)", re.S)
_VALUE = re.compile(r"<v>(.*?)</v>", re.S)


def _spreadsheet(content: bytes) -> str:
    """Rows as lines, cells separated by tabs. Words live in a shared table that
    cells point into by number."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        names = archive.namelist()
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            items = re.findall(
                r"<si\b[^>]*>(.*?)</si>", _part(archive, "xl/sharedStrings.xml"), re.S
            )
            shared = [_plain(i) for i in items]
        lines: list[str] = []
        size = 0
        sheets = sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
        for sheet in sheets:
            for row in re.findall(r"<row\b[^>]*>(.*?)</row>", _part(archive, sheet), re.S):
                cells = []
                for attributes, inner in _CELL.findall(row):
                    value = _VALUE.search(inner)
                    if 't="s"' in attributes and value and int(value[1]) < len(shared):
                        cells.append(shared[int(value[1])])
                    elif value:
                        cells.append(html.unescape(value[1]))
                    elif inner:
                        cells.append(_plain(inner))
                line = "\t".join(c for c in cells if c)
                if line:
                    lines.append(line)
                    size += len(line)
                if size > MAX_CHARS:
                    return "\n".join(lines)[:MAX_CHARS]
        return "\n".join(lines)[:MAX_CHARS]
