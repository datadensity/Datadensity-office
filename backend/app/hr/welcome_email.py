"""The welcome email to a new employee (D-048): plain text and HTML, with the
E-ID card and the joining letter attached. Pure: builds the message only."""

from dataclasses import dataclass
from datetime import date
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from html import escape


@dataclass(frozen=True)
class Welcome:
    organization: str
    sender_email: str  # the connected Gmail address
    employee_name: str
    employee_email: str
    designation: str
    department: str | None
    employee_code: str
    joining_date: date | None
    signatory_name: str
    signatory_title: str
    portal_url: str | None  # None until the employee portal exists (H2)


def _first(name: str) -> str:
    return name.split()[0] if name.split() else name


def subject(w: Welcome) -> str:
    return f"Welcome to {w.organization}, {_first(w.employee_name)}"


def text_body(w: Welcome) -> str:
    joining = w.joining_date.strftime("%d %B %Y") if w.joining_date else None
    role = w.designation + (f", {w.department}" if w.department else "")
    lines = [
        f"Dear {_first(w.employee_name)},",
        "",
        f"Congratulations, and welcome to {w.organization}! We are delighted to have you "
        f"join us as {role}.",
        "",
        "Your onboarding is complete. Your details:",
        f"  Employee code: {w.employee_code}",
        f"  Designation:   {role}",
    ]
    if joining:
        lines.append(f"  Joining date:  {joining}")
    lines += [
        "",
        "Attached to this email:",
        "  - Your joining letter, with the company policies you accepted (PDF)",
        "  - Your E-ID card (PNG). Keep it on your phone or print it.",
        "",
        "Sign in to the employee portal with your employee code and the 6-digit PIN you "
        "chose. Keep your PIN private: nobody from the company will ever ask for it.",
    ]
    if w.portal_url:
        lines.append(f"Employee portal: {w.portal_url}")
    lines += [
        "",
        "If anything in your details needs correcting, reply to this email.",
        "",
        "We look forward to working with you.",
        "",
        "Warm regards,",
        w.signatory_name,
        w.signatory_title,
        w.organization,
    ]
    return "\n".join(lines)


def html_body(w: Welcome) -> str:
    e = escape
    joining = w.joining_date.strftime("%d %B %Y") if w.joining_date else None
    role = e(w.designation + (f", {w.department}" if w.department else ""))
    rows = [("Employee code", e(w.employee_code)), ("Designation", role)]
    if joining:
        rows.append(("Joining date", e(joining)))
    table = "".join(
        f'<tr><td style="padding:6px 16px 6px 0;color:#5c5c5c">{k}</td>'
        f'<td style="padding:6px 0;color:#1a1a1a;font-weight:600">{v}</td></tr>'
        for k, v in rows
    )
    portal = (
        f'<p style="margin:0 0 16px">Employee portal: <a href="{e(w.portal_url)}" '
        f'style="color:#e8590c">{e(w.portal_url)}</a></p>'
        if w.portal_url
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
<div style="color:#ffffff;font-size:20px;font-weight:700">{e(w.organization)}</div>
</td></tr>
<tr><td style="height:4px;background:#e8590c;line-height:4px;font-size:0">&nbsp;</td></tr>
<tr><td style="padding:32px">
<p style="margin:0 0 16px">Dear {e(_first(w.employee_name))},</p>
<p style="margin:0 0 16px">Congratulations, and welcome to {e(w.organization)}! We are delighted
to have you join us as <strong>{role}</strong>.</p>
<p style="margin:0 0 8px">Your onboarding is complete. Your details:</p>
<table role="presentation" cellpadding="0" cellspacing="0" style="margin:0 0 20px">{table}</table>
<p style="margin:0 0 8px">Attached to this email:</p>
<ul style="margin:0 0 16px;padding-left:20px">
<li>Your <strong>joining letter</strong>, with the company policies you accepted (PDF)</li>
<li>Your <strong>E-ID card</strong> (PNG). Keep it on your phone or print it.</li>
</ul>
<p style="margin:0 0 16px">Sign in to the employee portal with your employee code and the 6-digit
PIN you chose. Keep your PIN private: nobody from the company will ever ask for it.</p>
{portal}
<p style="margin:0 0 16px">If anything in your details needs correcting, reply to this email.</p>
<p style="margin:0 0 24px">We look forward to working with you.</p>
<p style="margin:0">Warm regards,<br><strong>{e(w.signatory_name)}</strong><br>
{e(w.signatory_title)}<br>{e(w.organization)}</p>
</td></tr>
</table>
</td></tr></table>
</body></html>"""


def build(w: Welcome, *, id_card_png: bytes, joining_letter_pdf: bytes) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((w.organization, w.sender_email))
    msg["To"] = formataddr((w.employee_name, w.employee_email))
    msg["Subject"] = subject(w)
    msg["Message-ID"] = make_msgid(domain=w.sender_email.rpartition("@")[2] or None)
    msg.set_content(text_body(w))
    msg.add_alternative(html_body(w), subtype="html")
    safe = "".join(c if c.isalnum() else "-" for c in w.employee_code)
    msg.add_attachment(
        joining_letter_pdf,
        maintype="application",
        subtype="pdf",
        filename=f"Joining-letter-{safe}.pdf",
    )
    msg.add_attachment(id_card_png, maintype="image", subtype="png", filename=f"E-ID-{safe}.png")
    return msg
