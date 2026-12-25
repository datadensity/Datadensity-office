"""Dates of an exit (D-050). Pure.

- The employee works normally up to and including the last working day.
- The relieving job runs that day at 18:00 in the organisation's time zone:
  it marks them EXITED and emails the relieving letter.
- From the next day the portal is read-only (documents, claims to follow);
  it closes PORTAL_DAYS_AFTER_EXIT days after the last working day.
"""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

PORTAL_DAYS_AFTER_EXIT = 90
RELIEVING_AT = time(18, 0)
MAX_NOTICE_DAYS = 180  # how far ahead a last working day may be recorded


def relieving_time(last_day: date, timezone: str) -> datetime:
    return datetime.combine(last_day, RELIEVING_AT, tzinfo=ZoneInfo(timezone))


def portal_last_day(last_day: date) -> date:
    return last_day + timedelta(days=PORTAL_DAYS_AFTER_EXIT)


def access_ends_at(last_day: date, timezone: str) -> datetime:
    """The end of the portal's last day: midnight after it, local time."""
    end = portal_last_day(last_day) + timedelta(days=1)
    return datetime.combine(end, time(0, 0), tzinfo=ZoneInfo(timezone))


def has_left(last_day: date | None, today: date) -> bool:
    return last_day is not None and today > last_day


def exit_problems(
    *,
    last_day: date,
    resignation_date: date | None,
    joined_on: date | None,
    today: date,
) -> dict[str, str]:
    problems: dict[str, str] = {}
    if joined_on and last_day < joined_on:
        problems["last_working_day"] = "The last working day can't be before the joining date."
    elif (last_day - today).days > MAX_NOTICE_DAYS:
        problems["last_working_day"] = (
            f"Record the exit at most {MAX_NOTICE_DAYS} days before the last working day."
        )
    if resignation_date:
        if resignation_date > today:
            problems["resignation_date"] = "The resignation date can't be in the future."
        elif resignation_date > last_day:
            problems["resignation_date"] = (
                "The resignation date can't be after the last working day."
            )
        elif joined_on and resignation_date < joined_on:
            problems["resignation_date"] = "The resignation date is before the joining date."
    return problems
