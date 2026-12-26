"""An email written as a PDF (D-056), so an invoice or receipt in the body of an
email is filed and read like an attached one.

Plain layout: who sent it, when, the subject, then the text. The built-in PDF
fonts cover Latin text only: "₹" is written as "INR" and other characters they
can't show become "?". The reader sees the same text as the person.
"""

import io
from datetime import datetime
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

MAX_CHARS = 20_000
# The attachment id that stands for the email itself (gmail_sync, gateway.fetch).
EMAIL_BODY = "email-body"


def _printable(text: str) -> str:
    text = text.replace("₹", "INR ")
    return text.encode("cp1252", "replace").decode("cp1252")


def email_pdf(*, sender: str, subject: str, received_at: datetime, text: str) -> bytes:
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    small = styles["Normal"].clone("meta", fontSize=9, textColor="#555555")
    story = [
        Paragraph(escape(_printable(subject or "(no subject)")), styles["Heading2"]),
        Paragraph(escape(_printable(f"From: {sender}")), small),
        Paragraph(f"Received: {received_at:%d %b %Y %H:%M} UTC", small),
        Paragraph("Saved from email by Datadensity office.", small),
        Spacer(1, 6 * mm),
    ]
    for para in _printable(text[:MAX_CHARS]).split("\n\n"):
        lines = [escape(line) for line in para.strip().splitlines()]
        if lines:
            story.append(Paragraph("<br/>".join(lines), body))
    out = io.BytesIO()
    SimpleDocTemplate(
        out,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=_printable(subject)[:200],
    ).build(story)
    return out.getvalue()
