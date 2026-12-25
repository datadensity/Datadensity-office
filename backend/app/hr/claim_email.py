"""Emails to an employee about their reimbursement claim (D-049): approved,
rejected or paid. Plain text and HTML, same look as the welcome email. Pure."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from enum import StrEnum
from html import escape

from app.finance.invoice_document import format_amount


class ClaimEvent(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"
    PAID = "paid"


@dataclass(frozen=True)
class ClaimNotice:
    event: ClaimEvent
    organization: str
    sender_email: str
    employee_name: str
    employee_email: str
    claim_number: str
    category: str
    description: str
    expense_date: date
    amount: Decimal
    currency: str
    note: str | None  # the manager's note (the reason, when rejected)
    payment_reference: str | None
    portal_url: str


def _first(name: str) -> str:
    return name.split()[0] if name.split() else name


def money(n: ClaimNotice) -> str:
    return f"{n.currency} {format_amount(n.amount.quantize(Decimal('0.01')), n.currency)}"


def subject(n: ClaimNotice) -> str:
    return {
        ClaimEvent.APPROVED: f"Your claim {n.claim_number} is approved",
        ClaimEvent.REJECTED: f"Your claim {n.claim_number} was not approved",
        ClaimEvent.PAID: f"Your claim {n.claim_number} has been paid",
    }[n.event]


def _opening(n: ClaimNotice) -> str:
    return {
        ClaimEvent.APPROVED: f"Your reimbursement claim for {money(n)} has been approved. "
        "It will be paid to your bank account soon.",
        ClaimEvent.REJECTED: f"Your reimbursement claim for {money(n)} was not approved.",
        ClaimEvent.PAID: f"Your reimbursement claim for {money(n)} has been paid.",
    }[n.event]


def _rows(n: ClaimNotice) -> list[tuple[str, str]]:
    rows = [
        ("Claim", n.claim_number),
        ("Amount", money(n)),
        ("Spent on", n.expense_date.strftime("%d %B %Y")),
        ("Category", n.category),
        ("For", n.description),
    ]
    if n.event == ClaimEvent.PAID and n.payment_reference:
        rows.append(("Payment reference", n.payment_reference))
    if n.note:
        rows.append(("Reason" if n.event == ClaimEvent.REJECTED else "Note", n.note))
    return rows


def text_body(n: ClaimNotice) -> str:
    lines = [f"Dear {_first(n.employee_name)},", "", _opening(n), ""]
    lines += [f"  {k}: {v}" for k, v in _rows(n)]
    lines += ["", f"See all your claims in the employee portal: {n.portal_url}"]
    if n.event == ClaimEvent.REJECTED:
        lines += ["If you have questions about this decision, reply to this email."]
    lines += ["", "Regards,", n.organization]
    return "\n".join(lines)


def html_body(n: ClaimNotice) -> str:
    e = escape
    table = "".join(
        f'<tr><td style="padding:6px 16px 6px 0;color:#5c5c5c;vertical-align:top">{e(k)}</td>'
        f'<td style="padding:6px 0;color:#1a1a1a;font-weight:600">{e(v)}</td></tr>'
        for k, v in _rows(n)
    )
    question = (
        '<p style="margin:0 0 16px">If you have questions about this decision, '
        "reply to this email.</p>"
        if n.event == ClaimEvent.REJECTED
        else ""
    )
    return f"""<!DOCTYPE html>
<html><body style="margin:0;padding:0;background:#f4f4f4">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f4f4">
<tr><td align="center" style="padding:32px 16px">
<table role="presentation" width="600" cellpadding="0" cellspacing="0"
 style="max-width:600px;width:100%;background:#ffffff;font-family:Arial,Helvetica,sans-serif;
 font-size:15px;line-height:1.6;color:#1a1a1a">
<tr><td style="background:#111111;padding:24px 32px">
<div style="color:#ffffff;font-size:20px;font-weight:700">{e(n.organization)}</div>
</td></tr>
<tr><td style="height:4px;background:#e8590c;line-height:4px;font-size:0">&nbsp;</td></tr>
<tr><td style="padding:32px">
<p style="margin:0 0 16px">Dear {e(_first(n.employee_name))},</p>
<p style="margin:0 0 16px">{e(_opening(n))}</p>
<table role="presentation" cellpadding="0" cellspacing="0" style="margin:0 0 20px">{table}</table>
<p style="margin:0 0 16px">See all your claims in the
<a href="{e(n.portal_url)}" style="color:#e8590c">employee portal</a>.</p>
{question}
<p style="margin:0">Regards,<br>{e(n.organization)}</p>
</td></tr>
</table>
</td></tr></table>
</body></html>"""


def build(n: ClaimNotice) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((n.organization, n.sender_email))
    msg["To"] = formataddr((n.employee_name, n.employee_email))
    msg["Subject"] = subject(n)
    msg["Message-ID"] = make_msgid(domain=n.sender_email.rpartition("@")[2] or None)
    msg.set_content(text_body(n))
    msg.add_alternative(html_body(n), subtype="html")
    return msg
