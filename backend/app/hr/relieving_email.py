"""The email that carries the relieving letter (D-050). Pure: builds the message."""

from dataclasses import dataclass
from datetime import date
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from html import escape


@dataclass(frozen=True)
class Relieving:
    organization: str
    sender_email: str
    employee_name: str
    employee_email: str
    employee_code: str
    last_working_day: date
    portal_until: date | None  # the last day they can still sign in
    portal_url: str
    signatory_name: str
    signatory_title: str


def _first(name: str) -> str:
    return name.split()[0] if name.split() else name


def subject(r: Relieving) -> str:
    return f"Your relieving letter from {r.organization}"


def _portal(r: Relieving) -> str | None:
    if not r.portal_until:
        return None
    return (
        f"You can still sign in to the employee portal until {r.portal_until:%d %B %Y} to "
        "download your documents and follow any open reimbursement claims."
    )


def text_body(r: Relieving) -> str:
    lines = [
        f"Dear {_first(r.employee_name)},",
        "",
        f"Please find attached your relieving letter. Your last working day with "
        f"{r.organization} was {r.last_working_day:%d %B %Y}.",
    ]
    if note := _portal(r):
        lines += ["", note, f"Employee portal: {r.portal_url}"]
    lines += [
        "",
        "If anything in the letter needs correcting, reply to this email.",
        "",
        "Regards,",
        r.signatory_name,
        r.signatory_title,
        r.organization,
    ]
    return "\n".join(lines)


def html_body(r: Relieving) -> str:
    e = escape
    note = _portal(r)
    portal = (
        f'<p style="margin:0 0 16px">{e(note)} '
        f'<a href="{e(r.portal_url)}" style="color:#e8590c">Employee portal</a></p>'
        if note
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
<div style="color:#ffffff;font-size:20px;font-weight:700">{e(r.organization)}</div>
</td></tr>
<tr><td style="height:4px;background:#e8590c;line-height:4px;font-size:0">&nbsp;</td></tr>
<tr><td style="padding:32px">
<p style="margin:0 0 16px">Dear {e(_first(r.employee_name))},</p>
<p style="margin:0 0 16px">Please find attached your <strong>relieving letter</strong>. Your last
working day with {e(r.organization)} was {e(f"{r.last_working_day:%d %B %Y}")}.</p>
{portal}
<p style="margin:0 0 24px">If anything in the letter needs correcting, reply to this email.</p>
<p style="margin:0">Regards,<br><strong>{e(r.signatory_name)}</strong><br>
{e(r.signatory_title)}<br>{e(r.organization)}</p>
</td></tr>
</table>
</td></tr></table>
</body></html>"""


def build(r: Relieving, *, letter_pdf: bytes) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((r.organization, r.sender_email))
    msg["To"] = formataddr((r.employee_name, r.employee_email))
    msg["Subject"] = subject(r)
    msg["Message-ID"] = make_msgid(domain=r.sender_email.rpartition("@")[2] or None)
    msg.set_content(text_body(r))
    msg.add_alternative(html_body(r), subtype="html")
    safe = "".join(c if c.isalnum() else "-" for c in r.employee_code)
    msg.add_attachment(
        letter_pdf, maintype="application", subtype="pdf", filename=f"Relieving-letter-{safe}.pdf"
    )
    return msg
