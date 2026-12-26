"""The backend for the browser end-to-end tests (D-054): the real app, with
Google, Claude, Slack, Meta and Xero replaced by the same fakes the API tests
use, a throwaway SQLite database, and background jobs running as in production.

    uv run python -m tests.e2e_server --port 8100 --app-url http://localhost:3100

Never deployed: the production image copies only backend/app. It adds test-only
endpoints under /__e2e (no authentication, by design) for the browser tests:

    GET  /__e2e/google/consent   stands in for Google's consent screen
    POST /__e2e/reset            empty database, empty fake Google
    POST /__e2e/identity         who the next Google sign-in is
    GET  /__e2e/mail             the emails the app sent (parsed)
    POST /__e2e/inbox            an email arrives in the connected mailbox
    POST /__e2e/reader           what the AI document reader reads next
    POST /__e2e/copilot          what the copilot's model understands or answers next
"""

import argparse
import email
import tempfile
from datetime import UTC, datetime, timedelta
from email import policy
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import uvicorn
from cryptography.fernet import Fernet
from fastapi import APIRouter, FastAPI
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, SecretStr
from sqlalchemy import delete

from app.copilot.understanding import Understanding
from app.core.config import Environment, Settings
from app.db.base import Base
from app.documents.extraction import Extraction
from app.integrations.google_api import RetryPolicy
from app.main import create_app
from tests.fake_channel_apis import FakeChannelApis
from tests.fake_google_apis import FakeGoogleApis
from tests.fake_xero import FakeXero
from tests.support import FakeCopilot, FakeEmbedder, FakeGoogle, FakeReader, identity, migrate

NO_WAIT = RetryPolicy(max_attempts=3, base_delay=0, max_delay=0)


class BrowserGoogle(FakeGoogle):
    """FakeGoogle whose consent screen is a redirect on this server; it grants
    exactly the scopes the app asked for."""

    def __init__(self, server: str) -> None:
        super().__init__()
        self._server = server
        self.refresh_token = "refresh-e2e"

    def authorization_url(self, **kwargs: Any) -> str:
        self.last_authorization = kwargs
        self.scopes = frozenset(kwargs["scopes"])
        return f"{self._server}/__e2e/google/consent?" + urlencode({"state": kwargs["state"]})


class IdentityIn(BaseModel):
    email: str
    name: str = ""


class MailIn(BaseModel):
    sender: str
    subject: str
    text: str = ""
    labels: list[str] = ["INBOX"]
    pdf_name: str | None = None  # attach a small PDF with this file name
    days_ago: int = 0  # already in the mailbox for this long, not new mail


class CopilotIn(BaseModel):
    understanding: dict[str, Any] | None = None
    answer: str | None = None


TINY_PDF = (
    b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\n"
    b"trailer<</Root 1 0 R>>\n%%EOF\n"
)


def build(app_url: str, server: str, database: Path) -> FastAPI:
    database_url = f"sqlite+aiosqlite:///{database.as_posix()}"
    migrate(database_url)
    settings = Settings(
        _env_file=None,
        environment=Environment.TEST,
        database_url=database_url,
        secret_key=SecretStr("e2e-secret"),
        token_encryption_keys=[SecretStr(Fernet.generate_key().decode())],
        google_client_id="e2e.apps.googleusercontent.com",
        google_client_secret=SecretStr("e2e-secret"),
        app_url=app_url,
        jobs_in_process=True,
        rate_limits_enabled=False,
        cookie_secure=False,
        log_json=False,
    )
    google = BrowserGoogle(server)
    apis = FakeGoogleApis()
    reader, copilot = FakeReader(), FakeCopilot()
    app = create_app(
        settings,
        google_oauth=google,  # type: ignore[arg-type]
        google_http=apis.client(),
        google_retry=NO_WAIT,
        document_reader=reader,
        copilot_model=copilot,
        channels_http=FakeChannelApis().client(),
        accounting_http=FakeXero().client(),
        embedder=FakeEmbedder(),  # search by meaning, as with a Voyage key
    )
    app.include_router(_control(app, google, apis, reader, copilot))
    return app


def _control(
    app: FastAPI,
    google: BrowserGoogle,
    apis: FakeGoogleApis,
    reader: FakeReader,
    copilot: FakeCopilot,
) -> APIRouter:
    router = APIRouter(prefix="/__e2e", include_in_schema=False)
    settings: Settings = app.state.settings

    @router.get("/google/consent")
    async def consent(state: str) -> RedirectResponse:
        query = urlencode({"code": "ok", "state": state})
        return RedirectResponse(f"{settings.google_redirect_uri}?{query}", status_code=302)

    @router.post("/reset")
    async def reset() -> dict[str, bool]:
        async with app.state.runtime.session_factory() as db:
            for table in reversed(Base.metadata.sorted_tables):
                await db.execute(delete(table))
            await db.commit()
        apis.__init__()  # type: ignore[misc]
        reader.__init__()  # type: ignore[misc]
        copilot.__init__()  # type: ignore[misc]
        google.identity = identity("sub-owner", "owner@e2e.test")
        return {"ok": True}

    @router.post("/identity")
    async def set_identity(body: IdentityIn) -> dict[str, str]:
        sub = "sub-" + body.email.split("@")[0]
        google.identity = identity(sub, body.email)
        google.refresh_token = f"refresh-{sub}"
        apis.gmail_address = body.email
        return {"email": body.email}

    @router.get("/mail")
    async def sent_mail() -> list[dict[str, Any]]:
        out = []
        for raw in apis.gmail_sent:
            msg = email.message_from_bytes(raw, policy=policy.default)
            plain = msg.get_body(("plain",))
            out.append(
                {
                    "to": str(msg["To"]),
                    "from": str(msg["From"]),
                    "subject": str(msg["Subject"]),
                    "text": plain.get_content() if plain else "",
                    "attachments": [p.get_filename() for p in msg.iter_attachments()],
                }
            )
        return out

    @router.post("/inbox")
    async def arrive(body: MailIn) -> dict[str, str]:
        message_id = f"e2e-{len(apis.gmail) + 1}"
        # Each file name its own bytes: identical files would be one document (duplicates).
        pdf = TINY_PDF.replace(b"%%EOF", f"% {body.pdf_name}\n%%EOF".encode())
        files = [(body.pdf_name, "application/pdf", pdf)] if body.pdf_name else None
        apis.add_mail(
            message_id,
            sender=body.sender,
            subject=body.subject,
            text=body.text,
            files=files,
            labels=tuple(body.labels),
            received=datetime.now(UTC) - timedelta(days=body.days_ago) if body.days_ago else None,
            arrived=not body.days_ago,
        )
        return {"id": message_id}

    @router.post("/reader")
    async def queue_reading(body: dict[str, Any]) -> dict[str, int]:
        reader.results.append(Extraction.model_validate(body))
        return {"queued": len(reader.results)}

    @router.post("/copilot")
    async def queue_copilot(body: CopilotIn) -> dict[str, int]:
        if body.understanding is not None:
            copilot.readings.append(Understanding.model_validate(body.understanding))
        if body.answer is not None:
            copilot.answers.append(body.answer)
        return {"readings": len(copilot.readings), "answers": len(copilot.answers)}

    return router


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--app-url", default="http://localhost:3100")
    args = parser.parse_args()
    server = f"http://localhost:{args.port}"
    folder = Path(tempfile.mkdtemp(prefix="dd-e2e-"))
    app = build(args.app_url, server, folder / "e2e.db")
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
