import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.api.schemas.organizations import OrganizationOut
from app.db.models import UserSession


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    name: str | None
    picture_url: str | None


class MeOut(BaseModel):
    user: UserOut
    organizations: list[OrganizationOut]


class SessionOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    last_seen_at: datetime | None
    expires_at: datetime
    device: str
    current: bool

    @classmethod
    def of(cls, session: UserSession, *, current: bool) -> "SessionOut":
        return cls(
            id=session.id,
            created_at=session.created_at,
            last_seen_at=session.last_seen_at,
            expires_at=session.expires_at,
            device=describe_device(session.user_agent),
            current=current,
        )


def describe_device(user_agent: str | None) -> str:
    """'Chrome on Windows' from a user agent; enough to recognise a device."""
    ua = user_agent or ""
    browser = next(
        (
            name
            for token, name in (
                ("Edg/", "Edge"),
                ("OPR/", "Opera"),
                ("Firefox/", "Firefox"),
                ("Chrome/", "Chrome"),
                ("Safari/", "Safari"),
            )
            if token in ua
        ),
        "Browser",
    )
    system = next(
        (
            name
            for token, name in (
                ("Windows", "Windows"),
                ("iPhone", "iPhone"),
                ("iPad", "iPad"),
                ("Android", "Android"),
                ("Mac OS X", "macOS"),
                ("Linux", "Linux"),
            )
            if token in ua
        ),
        None,
    )
    return f"{browser} on {system}" if system else ("Unknown device" if not ua else browser)
