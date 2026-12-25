"""The joining letter sent with the welcome email (D-048): a one or two page PDF
on the organisation's letterhead, with the policies the employee accepted as an
annexure. Helvetica, like invoices (Latin script only; see progress.md)."""

import io
from dataclasses import dataclass
from datetime import date, datetime
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)

FONT, BOLD = "Helvetica", "Helvetica-Bold"
INK, MUTED, ORANGE = HexColor("#1a1a1a"), HexColor("#5c5c5c"), HexColor("#e8590c")
MARGIN = 20 * mm


@dataclass(frozen=True)
class LetterDetails:
    organization: str  # legal name
    address: str | None
    gstin: str | None
    email: str | None
    phone: str | None
    employee_name: str
    employee_address: str | None
    designation: str
    department: str | None
    employee_code: str
    joining_date: date | None
    issued_on: date
    signatory_name: str
    signatory_title: str
    policies: str
    policies_accepted_at: datetime | None
    policies_version: str | None
    timezone: str = "UTC"  # the organisation's, for the acceptance time


def _style(name: str, size: float = 10, bold: bool = False, color=INK, leading=None, **kw):
    return ParagraphStyle(
        name,
        fontName=BOLD if bold else FONT,
        fontSize=size,
        leading=leading or size * 1.45,
        textColor=color,
        **kw,
    )


BODY = _style("body", 10.5, spaceAfter=8)
SMALL = _style("small", 8.5, color=MUTED)
ORG = _style("org", 16, bold=True, leading=20)
TITLE = _style("title", 13, bold=True, spaceBefore=6, spaceAfter=10)
HEAD = _style("head", 10.5, bold=True, spaceBefore=6, spaceAfter=2)


def _p(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(text).replace("\n", "<br/>"), style)


def _date(d: date | None) -> str:
    return d.strftime("%d %B %Y") if d else "the date agreed with you"


def _letterhead(d: LetterDetails) -> list:
    contact = " · ".join(x for x in (d.phone, d.email) if x)
    out = [_p(d.organization, ORG)]
    if d.address:
        out.append(_p(d.address, SMALL))
    extra = " · ".join(x for x in (f"GSTIN {d.gstin}" if d.gstin else None, contact or None) if x)
    if extra:
        out.append(_p(extra, SMALL))
    out += [Spacer(1, 4), HRFlowable(width="100%", thickness=2, color=ORANGE), Spacer(1, 12)]
    return out


def _policies(text: str) -> list:
    """Numbered headings ('1. Code of conduct') in bold, the rest as paragraphs."""
    out: list = []
    for block in [b.strip() for b in text.strip().split("\n\n") if b.strip()]:
        first, _, rest = block.partition("\n")
        if rest and len(first) <= 80:
            out.append(KeepTogether([_p(first, HEAD), _p(rest, BODY)]))
        else:
            out.append(_p(block, BODY))
    return out


def render(d: LetterDetails) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=MARGIN,
        title=f"Joining letter: {d.employee_name}",
        author=d.organization,
    )
    first_name = d.employee_name.split()[0] if d.employee_name.split() else d.employee_name
    role = d.designation + (f", {d.department}" if d.department else "")
    s: list = _letterhead(d)
    s += [_p(f"Date: {_date(d.issued_on)}", BODY), _p(d.employee_name, _style("to", 10.5, True))]
    if d.employee_address:
        s.append(_p(d.employee_address, BODY))
    s += [
        Spacer(1, 6),
        _p("Joining letter", TITLE),
        _p(f"Dear {first_name},", BODY),
        _p(
            f"We are pleased to welcome you to {d.organization} as {role}. "
            f"This letter confirms your joining with effect from {_date(d.joining_date)}.",
            BODY,
        ),
        _p(
            f"Your employee code is {d.employee_code}. Please quote it in all correspondence "
            "with the company, and use it with your PIN to sign in to the employee portal.",
            BODY,
        ),
        _p(
            "Your employment is governed by the company's policies, which you read and accepted "
            "when you completed your onboarding. A copy is attached to this letter as Annexure A. "
            "Your remuneration and other terms are as communicated to you separately.",
            BODY,
        ),
        _p(
            "We look forward to working with you and wish you a rewarding career with us.",
            BODY,
        ),
        Spacer(1, 14),
        _p(f"For {d.organization}", BODY),
        Spacer(1, 22),
        _p(d.signatory_name, _style("sig", 10.5, True)),
        _p(d.signatory_title, BODY),
        Spacer(1, 16),
        _p(
            "This letter was issued electronically by LedgerPilot on behalf of the company "
            "and is valid without a physical signature.",
            SMALL,
        ),
        PageBreak(),
        *_letterhead(d),
        _p("Annexure A: Company policies", TITLE),
    ]
    if d.policies_accepted_at:
        local = d.policies_accepted_at.astimezone(ZoneInfo(d.timezone))
        stamp = local.strftime("%d %B %Y, %H:%M ") + (local.tzname() or d.timezone)
        version = f" (version {d.policies_version})" if d.policies_version else ""
        s.append(_p(f"Accepted by {d.employee_name} on {stamp}{version}.", SMALL))
        s.append(Spacer(1, 8))
    s += _policies(d.policies)
    doc.build(s)
    return buf.getvalue()
