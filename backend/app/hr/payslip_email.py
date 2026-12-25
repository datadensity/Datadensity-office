"""The email that carries a payslip (D-051). Pure: builds the message."""

from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from html import escape


@dataclass(frozen=True)
class PayslipMail:
    organization: str
    sender_email: str
    employee_name: str
    employee_email: str
    employee_code: str
    month_label: str  # "April 2026"
    month: str  # "2026-04"
    portal_url: str


def _first(name: str) -> str:
    return name.split()[0] if name.split() else name


def subject(m: PayslipMail) -> str:
    return f"Your payslip for {m.month_label}"


def text_body(m: PayslipMail) -> str:
    return "\n".join(
        [
            f"Dear {_first(m.employee_name)},",
            "",
            f"Your payslip for {m.month_label} is attached. You can also download it from "
            "the employee portal.",
            f"Employee portal: {m.portal_url}",
            "",
            "If anything on it looks wrong, reply to this email.",
            "",
            "Regards,",
            m.organization,
        ]
    )


def html_body(m: PayslipMail) -> str:
    e = escape
    return f"""<!DOCTYPE html>
<html><body style="margin:0;padding:0;background:#f4f4f4">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f4f4">
<tr><td align="center" style="padding:32px 16px">
<table role="presentation" width="600" cellpadding="0" cellspacing="0"
 style="max-width:600px;width:100%;background:#ffffff;font-family:Arial,Helvetica,sans-serif;
 font-size:15px;line-height:1.6;color:#1a1a1a">
<tr><td style="background:#111111;padding:24px 32px">
<div style="color:#ffffff;font-size:20px;font-weight:700">{e(m.organization)}</div>
</td></tr>
<tr><td style="height:4px;background:#e8590c;line-height:4px;font-size:0">&nbsp;</td></tr>
<tr><td style="padding:32px">
<p style="margin:0 0 16px">Dear {e(_first(m.employee_name))},</p>
<p style="margin:0 0 16px">Your <strong>payslip for {e(m.month_label)}</strong> is attached.
You can also download it from the
<a href="{e(m.portal_url)}" style="color:#e8590c">employee portal</a>.</p>
<p style="margin:0 0 24px">If anything on it looks wrong, reply to this email.</p>
<p style="margin:0">Regards,<br><strong>{e(m.organization)}</strong></p>
</td></tr>
</table>
</td></tr></table>
</body></html>"""


def build(m: PayslipMail, *, payslip_pdf: bytes) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((m.organization, m.sender_email))
    msg["To"] = formataddr((m.employee_name, m.employee_email))
    msg["Subject"] = subject(m)
    msg["Message-ID"] = make_msgid(domain=m.sender_email.rpartition("@")[2] or None)
    msg.set_content(text_body(m))
    msg.add_alternative(html_body(m), subtype="html")
    safe = "".join(ch if ch.isalnum() else "-" for ch in m.employee_code)
    msg.add_attachment(
        payslip_pdf,
        maintype="application",
        subtype="pdf",
        filename=f"Payslip-{m.month}-{safe}.pdf",
    )
    return msg
