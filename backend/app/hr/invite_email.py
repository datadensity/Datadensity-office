"""The email that carries a new employee's onboarding link (D-053). Pure: builds
the message only. The link works once and expires; the email says when."""

from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from html import escape


@dataclass(frozen=True)
class Invite:
    organization: str
    sender_email: str  # the connected Gmail address
    employee_name: str
    employee_email: str
    designation: str
    url: str
    expires: str  # already in the organisation's time zone, e.g. "26 Dec 2026, 14:30"
    signatory_name: str
    signatory_title: str


def _first(name: str) -> str:
    return name.split()[0] if name.split() else name


def subject(i: Invite) -> str:
    return f"Your onboarding at {i.organization}: please fill in your details"


def text_body(i: Invite) -> str:
    return "\n".join(
        [
            f"Dear {_first(i.employee_name)},",
            "",
            f"We are glad you are joining {i.organization} as {i.designation}.",
            "",
            "Please open the link below and fill in your details. Keep these ready:",
            "  - your Aadhaar card (front and back) and PAN card, as photos or PDFs",
            "  - a recent passport-size photo",
            "  - your bank account details",
            "",
            f"Onboarding link: {i.url}",
            "",
            f"The link works once and expires on {i.expires}. If it has expired, reply to "
            "this email and we will send a new one.",
            "",
            "At the end you choose a 6-digit PIN for the employee portal. Keep it private: "
            "nobody from the company will ever ask for it.",
            "",
            "Warm regards,",
            i.signatory_name,
            i.signatory_title,
            i.organization,
        ]
    )


def html_body(i: Invite) -> str:
    e = escape
    return f"""<!DOCTYPE html>
<html><body style="margin:0;padding:0;background:#f4f4f4">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f4f4">
<tr><td align="center" style="padding:32px 16px">
<table role="presentation" width="600" cellpadding="0" cellspacing="0"
 style="max-width:600px;width:100%;background:#ffffff;font-family:Arial,Helvetica,sans-serif;
 font-size:15px;line-height:1.6;color:#1a1a1a">
<tr><td style="background:#111111;padding:24px 32px">
<div style="color:#ffffff;font-size:20px;font-weight:700">{e(i.organization)}</div>
</td></tr>
<tr><td style="height:4px;background:#e8590c;line-height:4px;font-size:0">&nbsp;</td></tr>
<tr><td style="padding:32px">
<p style="margin:0 0 16px">Dear {e(_first(i.employee_name))},</p>
<p style="margin:0 0 16px">We are glad you are joining {e(i.organization)} as
<strong>{e(i.designation)}</strong>.</p>
<p style="margin:0 0 8px">Please open the link below and fill in your details. Keep these ready:</p>
<ul style="margin:0 0 20px;padding-left:20px">
<li>your Aadhaar card (front and back) and PAN card, as photos or PDFs</li>
<li>a recent passport-size photo</li>
<li>your bank account details</li>
</ul>
<p style="margin:0 0 20px"><a href="{e(i.url)}"
 style="display:inline-block;background:#e8590c;color:#111111;font-weight:700;
 text-decoration:none;padding:12px 24px">Fill in my details</a></p>
<p style="margin:0 0 16px;font-size:13px;color:#5c5c5c">Or copy this address into your browser:<br>
<a href="{e(i.url)}" style="color:#e8590c;word-break:break-all">{e(i.url)}</a></p>
<p style="margin:0 0 16px">The link works once and expires on <strong>{e(i.expires)}</strong>.
If it has expired, reply to this email and we will send a new one.</p>
<p style="margin:0 0 24px">At the end you choose a 6-digit PIN for the employee portal. Keep it
private: nobody from the company will ever ask for it.</p>
<p style="margin:0">Warm regards,<br><strong>{e(i.signatory_name)}</strong><br>
{e(i.signatory_title)}<br>{e(i.organization)}</p>
</td></tr>
</table>
</td></tr></table>
</body></html>"""


def build(i: Invite) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((i.organization, i.sender_email))
    msg["To"] = formataddr((i.employee_name, i.employee_email))
    msg["Subject"] = subject(i)
    msg["Message-ID"] = make_msgid(domain=i.sender_email.rpartition("@")[2] or None)
    msg.set_content(text_body(i))
    msg.add_alternative(html_body(i), subtype="html")
    return msg


def expires_text(at: datetime) -> str:
    return at.strftime("%d %b %Y, %H:%M")
