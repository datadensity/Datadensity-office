from pydantic import BaseModel


class GoogleConnectionOut(BaseModel):
    connected: bool
    google_email: str | None
    scopes: list[str]
    connected_at: str | None
