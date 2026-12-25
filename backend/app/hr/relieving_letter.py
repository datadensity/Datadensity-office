"""The relieving letter (D-050): confirms the employee is relieved of their
duties at the close of their last working day. One page, on the letterhead.
Neutral words for every reason: it is a record, not a reference."""

import io
from dataclasses import dataclass
from datetime import date

from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Spacer

from app.hr.letters import (
    BODY,
    MARGIN,
    STRONG,
    TITLE,
    Letterhead,
    letterhead,
    long_date,
    p,
    signature,
)
from app.models.employees import ExitReason


@dataclass(frozen=True)
class RelievingDetails(Letterhead):
    employee_name: str
    employee_address: str | None
    employee_code: str
    designation: str
    department: str | None
    joined_on: date | None
    last_working_day: date
    reason: ExitReason
    resignation_date: date | None
    issued_on: date
    signatory_name: str
    signatory_title: str


def opening(d: RelievingDetails) -> str:
    close = (
        f"you are relieved of your duties with {d.organization} at the close of business "
        f"on {long_date(d.last_working_day)}"
    )
    if d.reason == ExitReason.RESIGNED:
        dated = f" dated {long_date(d.resignation_date)}" if d.resignation_date else ""
        return (
            f"This refers to your resignation{dated}. We confirm that it has been accepted "
            f"and that {close}."
        )
    if d.reason == ExitReason.CONTRACT_ENDED:
        return f"On the completion of your contract, we confirm that {close}."
    if d.reason == ExitReason.RETIRED:
        return f"On your retirement, we confirm that {close}."
    return f"We confirm that {close}."


def tenure(d: RelievingDetails) -> str:
    role = d.designation + (f", {d.department}" if d.department else "")
    since = f" from {long_date(d.joined_on)}" if d.joined_on else ""
    return (
        f"You were employed with us as {role}{since} to {long_date(d.last_working_day)}, "
        f"with employee code {d.employee_code}."
    )


def closing(d: RelievingDetails) -> str:
    if d.reason in (ExitReason.RESIGNED, ExitReason.RETIRED, ExitReason.CONTRACT_ENDED):
        return (
            f"We thank you for your contribution to {d.organization} and wish you every "
            "success in the future."
        )
    return "We wish you the best for the future."


def render(d: RelievingDetails) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=MARGIN,
        title=f"Relieving letter: {d.employee_name}",
        author=d.organization,
    )
    first = d.employee_name.split()[0] if d.employee_name.split() else d.employee_name
    s: list = letterhead(d)
    s += [p(f"Date: {long_date(d.issued_on)}", BODY), p(d.employee_name, STRONG)]
    if d.employee_address:
        s.append(p(d.employee_address, BODY))
    s += [
        Spacer(1, 6),
        p("Relieving letter", TITLE),
        p(f"Dear {first},", BODY),
        p(opening(d), BODY),
        p(tenure(d), BODY),
        p(
            "Your full and final settlement, including any dues payable to you and anything "
            "to be returned to the company, will be completed as per company policy.",
            BODY,
        ),
        p(closing(d), BODY),
        *signature(d.organization, d.signatory_name, d.signatory_title),
    ]
    doc.build(s)
    return buf.getvalue()
