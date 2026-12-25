"""The monthly payslip PDF (D-051). Drawn from the stored payslip, so a
download always shows what was approved."""

import io
from dataclasses import dataclass
from decimal import Decimal

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Spacer, Table, TableStyle

from app.hr.letters import (
    BODY,
    BOLD,
    FONT,
    INK,
    LINE,
    MARGIN,
    MUTED,
    ORANGE,
    SMALL,
    TITLE,
    Letterhead,
    letterhead,
    money,
    p,
)
from app.models.payroll import PayAddition, TdsStatus


@dataclass(frozen=True)
class PayslipDetails(Letterhead):
    month_label: str  # "April 2026"
    employee_name: str
    employee_code: str
    designation: str | None
    pan: str | None
    bank_last4: str | None
    days_in_month: int
    paid_days: Decimal
    unpaid_days: Decimal
    basic: Decimal
    hra: Decimal
    special: Decimal
    additions: list[PayAddition]
    gross: Decimal
    tds: Decimal
    tds_status: TdsStatus
    net: Decimal
    ytd_gross: Decimal
    ytd_tds: Decimal
    projected_annual_tax: Decimal
    tax_table: str  # "2026-27"
    currency: str


def _days(d: Decimal) -> str:
    return f"{d.normalize():f}"


def tds_line(d: PayslipDetails) -> str:
    if d.tds_status == TdsStatus.HELD:
        return f"Income tax (TDS) of {money(d.tds, d.currency)} was deducted this month."
    if d.tds_status == TdsStatus.NIL:
        return "No income tax (TDS) was deducted this month: none is due on your projected salary."
    return (
        "No income tax (TDS) was deducted this month. Any tax still due for the year is "
        "deducted in later months."
    )


def _table(rows: list[list[str]], widths: list[float], *, total_rows: int = 1) -> Table:
    t = Table(rows, colWidths=widths, hAlign="LEFT")
    style = [
        ("FONT", (0, 0), (-1, -1), FONT, 9.5),
        ("TEXTCOLOR", (0, 0), (-1, -1), INK),
        ("FONT", (0, 0), (-1, 0), BOLD, 9.5),
        ("LINEBELOW", (0, 0), (-1, 0), 1, ORANGE),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    if total_rows:
        style += [
            ("LINEABOVE", (0, -total_rows), (-1, -total_rows), 0.75, LINE),
            ("FONT", (0, -total_rows), (-1, -1), BOLD, 9.5),
        ]
    t.setStyle(TableStyle(style))
    return t


def render(d: PayslipDetails) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=MARGIN,
        title=f"Payslip {d.month_label}: {d.employee_name}",
        author=d.organization,
    )
    width = A4[0] - 2 * MARGIN
    c = d.currency

    info = [
        ["Employee", d.employee_name, "Employee code", d.employee_code],
        ["Designation", d.designation or "-", "PAN", d.pan or "-"],
        [
            "Paid days",
            f"{_days(d.paid_days)} of {d.days_in_month}",
            "Unpaid leave",
            f"{_days(d.unpaid_days)} days",
        ],
        [
            "Bank account",
            f"ending {d.bank_last4}" if d.bank_last4 else "-",
            "Tax year",
            d.tax_table,
        ],
    ]
    info_t = Table(info, colWidths=[width * 0.18, width * 0.32, width * 0.18, width * 0.32])
    info_t.setStyle(
        TableStyle(
            [
                ("FONT", (0, 0), (-1, -1), FONT, 9.5),
                ("TEXTCOLOR", (0, 0), (0, -1), MUTED),
                ("TEXTCOLOR", (2, 0), (2, -1), MUTED),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )

    earnings = [["Earnings", "Amount"]]
    earnings += [
        ["Basic", money(d.basic, c)],
        ["House rent allowance", money(d.hra, c)],
        ["Special allowance", money(d.special, c)],
    ]
    earnings += [[a.label, money(a.amount, c)] for a in d.additions]
    earnings.append(["Gross pay", money(d.gross, c)])

    deductions = [
        ["Deductions", "Amount"],
        ["Income tax (TDS)", money(d.tds, c)],
        ["Total deductions", money(d.tds, c)],
    ]
    year = [
        ["This tax year so far", "Amount"],
        ["Gross pay", money(d.ytd_gross, c)],
        ["Income tax (TDS) deducted", money(d.ytd_tds, c)],
        ["Projected tax for the year", money(d.projected_annual_tax, c)],
    ]

    net = Table([["Net pay", money(d.net, c)]], colWidths=[width * 0.6, width * 0.4])
    net.setStyle(
        TableStyle(
            [
                ("FONT", (0, 0), (-1, -1), BOLD, 12),
                ("TEXTCOLOR", (0, 0), (-1, -1), INK),
                ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                ("LINEABOVE", (0, 0), (-1, 0), 2, ORANGE),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )

    s: list = letterhead(d)
    s += [
        p(f"Payslip for {d.month_label}", TITLE),
        info_t,
        Spacer(1, 10),
        _table(earnings, [width * 0.6, width * 0.4]),
        Spacer(1, 8),
        _table(deductions, [width * 0.6, width * 0.4]),
        Spacer(1, 6),
        net,
        Spacer(1, 10),
        p(tds_line(d), BODY),
        Spacer(1, 4),
        _table(year, [width * 0.6, width * 0.4], total_rows=0),
        Spacer(1, 14 * mm / 4),
        p(
            "Tax is worked out under the new tax regime. This payslip was issued electronically "
            "by Datadensity office on behalf of the company and needs no signature.",
            SMALL,
        ),
    ]
    doc.build(s)
    return buf.getvalue()
