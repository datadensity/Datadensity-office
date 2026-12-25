"""What every HR letter shares (D-048, D-050): the letterhead, type styles and
date format. Helvetica, like invoices (Latin script only; see progress.md), so
amounts are written "INR 45,000.00", never with the rupee sign."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Paragraph, Spacer

from app.finance.invoice_document import format_amount

FONT, BOLD = "Helvetica", "Helvetica-Bold"
INK, MUTED, ORANGE = HexColor("#1a1a1a"), HexColor("#5c5c5c"), HexColor("#e8590c")
LINE = HexColor("#dddddd")
MARGIN = 20 * mm


@dataclass(frozen=True)
class Letterhead:
    organization: str  # legal name
    address: str | None
    gstin: str | None
    email: str | None
    phone: str | None


def style(name: str, size: float = 10, bold: bool = False, color=INK, leading=None, **kw):
    return ParagraphStyle(
        name,
        fontName=BOLD if bold else FONT,
        fontSize=size,
        leading=leading or size * 1.45,
        textColor=color,
        **kw,
    )


BODY = style("body", 10.5, spaceAfter=8)
SMALL = style("small", 8.5, color=MUTED)
ORG = style("org", 16, bold=True, leading=20)
TITLE = style("title", 13, bold=True, spaceBefore=6, spaceAfter=10)
HEAD = style("head", 10.5, bold=True, spaceBefore=6, spaceAfter=2)
STRONG = style("strong", 10.5, bold=True)


def p(text: str, st: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(text).replace("\n", "<br/>"), st)


def long_date(d: date | None, missing: str = "the date agreed with you") -> str:
    return d.strftime("%d %B %Y") if d else missing


def money(amount: Decimal, currency: str) -> str:
    return f"{currency} {format_amount(amount.quantize(Decimal('0.01')), currency)}"


def letterhead(h: Letterhead) -> list:
    contact = " · ".join(x for x in (h.phone, h.email) if x)
    out = [p(h.organization, ORG)]
    if h.address:
        out.append(p(h.address, SMALL))
    extra = " · ".join(x for x in (f"GSTIN {h.gstin}" if h.gstin else None, contact or None) if x)
    if extra:
        out.append(p(extra, SMALL))
    out += [Spacer(1, 4), HRFlowable(width="100%", thickness=2, color=ORANGE), Spacer(1, 12)]
    return out


def signature(organization: str, name: str, title: str) -> list:
    return [
        Spacer(1, 14),
        p(f"For {organization}", BODY),
        Spacer(1, 22),
        p(name, STRONG),
        p(title, BODY),
        Spacer(1, 16),
        p(
            "This letter was issued electronically by Datadensity office on behalf of the company "
            "and is valid without a physical signature.",
            SMALL,
        ),
    ]
