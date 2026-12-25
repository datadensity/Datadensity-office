"""The joining letter sent with the welcome email (D-048): a PDF on the
organisation's letterhead, with the policies the employee accepted as
Annexure A and, when a salary is set, the salary as Annexure B (D-050)."""

import io
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, PageBreak, SimpleDocTemplate, Spacer, Table, TableStyle

from app.hr.letters import (
    BODY,
    BOLD,
    FONT,
    HEAD,
    INK,
    LINE,
    MARGIN,
    MUTED,
    SMALL,
    STRONG,
    TITLE,
    Letterhead,
    letterhead,
    long_date,
    money,
    p,
    signature,
)


@dataclass(frozen=True)
class LetterDetails(Letterhead):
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
    monthly_gross: Decimal | None = None
    currency: str = "INR"


def _policies(text: str) -> list:
    """Numbered headings ('1. Code of conduct') in bold, the rest as paragraphs."""
    out: list = []
    for block in [b.strip() for b in text.strip().split("\n\n") if b.strip()]:
        first, _, rest = block.partition("\n")
        if rest and len(first) <= 80:
            out.append(KeepTogether([p(first, HEAD), p(rest, BODY)]))
        else:
            out.append(p(block, BODY))
    return out


def _salary(d: LetterDetails, gross: Decimal) -> list:
    rows = [
        ["Monthly gross salary", money(gross, d.currency)],
        ["Annual gross salary (12 months)", money(gross * 12, d.currency)],
    ]
    table = Table(rows, colWidths=[95 * mm, 70 * mm], hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("FONT", (0, 0), (0, -1), FONT, 10.5),
                ("FONT", (1, 0), (1, -1), BOLD, 10.5),
                ("TEXTCOLOR", (0, 0), (0, -1), MUTED),
                ("TEXTCOLOR", (1, 0), (1, -1), INK),
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                ("LINEBELOW", (0, 0), (-1, -1), 0.5, LINE),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    return [
        p("Annexure B: Salary", TITLE),
        p(f"{d.employee_name} · {d.employee_code} · {d.designation}", SMALL),
        Spacer(1, 10),
        table,
        Spacer(1, 12),
        p(
            "The salary is paid monthly, at the end of each month, to your bank account on "
            "record. Income tax (TDS), provident fund, professional tax and other deductions "
            "required by law are made from it where they apply. Please keep your salary "
            "details confidential.",
            BODY,
        ),
    ]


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
    pay = (
        "Your salary is set out in Annexure B. Other terms are as communicated to you separately."
        if d.monthly_gross
        else "Your remuneration and other terms are as communicated to you separately."
    )
    s: list = letterhead(d)
    s += [p(f"Date: {long_date(d.issued_on)}", BODY), p(d.employee_name, STRONG)]
    if d.employee_address:
        s.append(p(d.employee_address, BODY))
    s += [
        Spacer(1, 6),
        p("Joining letter", TITLE),
        p(f"Dear {first_name},", BODY),
        p(
            f"We are pleased to welcome you to {d.organization} as {role}. "
            f"This letter confirms your joining with effect from {long_date(d.joining_date)}.",
            BODY,
        ),
        p(
            f"Your employee code is {d.employee_code}. Please quote it in all correspondence "
            "with the company, and use it with your PIN to sign in to the employee portal.",
            BODY,
        ),
        p(
            "Your employment is governed by the company's policies, which you read and accepted "
            "when you completed your onboarding. A copy is attached to this letter as Annexure A. "
            + pay,
            BODY,
        ),
        p("We look forward to working with you and wish you a rewarding career with us.", BODY),
        *signature(d.organization, d.signatory_name, d.signatory_title),
        PageBreak(),
        *letterhead(d),
        p("Annexure A: Company policies", TITLE),
    ]
    if d.policies_accepted_at:
        local = d.policies_accepted_at.astimezone(ZoneInfo(d.timezone))
        stamp = local.strftime("%d %B %Y, %H:%M ") + (local.tzname() or d.timezone)
        version = f" (version {d.policies_version})" if d.policies_version else ""
        s.append(p(f"Accepted by {d.employee_name} on {stamp}{version}.", SMALL))
        s.append(Spacer(1, 8))
    s += _policies(d.policies)
    if d.monthly_gross:
        s += [PageBreak(), *letterhead(d), *_salary(d, d.monthly_gross)]
    doc.build(s)
    return buf.getvalue()
