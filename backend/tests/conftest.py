import asyncio
import os
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Environment, Settings
from app.db.session import create_engine, create_session_factory
from app.integrations.google_api import GoogleAccessTokens, GoogleApi, RetryPolicy
from app.main import create_app
from app.storage.idempotency import IdempotencyStore
from app.storage.locks import LocalWriteLock
from app.storage.sheets_client import SheetsClient
from app.storage.sheets_repository import SheetsRepository
from tests.fake_channel_apis import FakeChannelApis
from tests.fake_google_apis import FakeGoogleApis
from tests.fake_xero import CLIENT_ID as XERO_CLIENT_ID
from tests.fake_xero import CLIENT_SECRET as XERO_CLIENT_SECRET
from tests.fake_xero import FakeXero
from tests.support import (
    API,
    FRONTEND,
    FakeCopilot,
    FakeEmbedder,
    FakeGoogle,
    FakeReader,
    migrate,
    setup_org,
)

SLACK_SIGNING_SECRET = "slack-signing-secret"
WHATSAPP_APP_SECRET = "meta-app-secret"
NO_WAIT = RetryPolicy(max_attempts=5, base_delay=0, max_delay=0)


# Set to a Postgres URL (postgresql+asyncpg://…) to run every test against
# Postgres instead of a fresh SQLite file. Each test starts from an empty schema.
# CI does this; see docs/testing.md.
POSTGRES_URL = os.environ.get("TEST_DATABASE_URL")


def _empty_postgres(url: str) -> str:
    async def reset() -> None:
        engine = create_engine(url)
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
        await engine.dispose()

    asyncio.run(reset())
    return url


@pytest.fixture
def settings(tmp_path) -> Settings:
    database_url = (
        _empty_postgres(POSTGRES_URL)
        if POSTGRES_URL
        else f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}"
    )
    return Settings(
        _env_file=None,
        environment=Environment.TEST,
        database_url=database_url,
        secret_key=SecretStr("test-secret"),
        token_encryption_keys=[SecretStr(Fernet.generate_key().decode())],
        google_client_id="client-id.apps.googleusercontent.com",
        google_client_secret=SecretStr("client-secret"),
        slack_client_id="slack-client",
        slack_client_secret=SecretStr("slack-secret"),
        slack_signing_secret=SecretStr(SLACK_SIGNING_SECRET),
        whatsapp_app_secret=SecretStr(WHATSAPP_APP_SECRET),
        whatsapp_verify_token=SecretStr("verify-me"),
        xero_client_id=XERO_CLIENT_ID,
        xero_client_secret=SecretStr(XERO_CLIENT_SECRET),
        frontend_url=FRONTEND,
        cors_origins=[FRONTEND],
        # Tests run jobs explicitly (see the `jobs` fixture), never in the background.
        jobs_in_process=False,
    )


@pytest.fixture
def google() -> FakeGoogle:
    return FakeGoogle()


@pytest.fixture
def google_apis() -> FakeGoogleApis:
    return FakeGoogleApis()


@pytest.fixture
def channel_apis() -> FakeChannelApis:
    return FakeChannelApis()


@pytest.fixture
def xero() -> FakeXero:
    return FakeXero()


@pytest.fixture
def reader() -> FakeReader:
    return FakeReader()


@pytest.fixture
def copilot() -> FakeCopilot:
    return FakeCopilot()


@pytest.fixture
def embedder(request) -> FakeEmbedder | None:
    """Search by meaning, as with a Voyage key; @pytest.mark.words_only: without one."""
    return None if request.node.get_closest_marker("words_only") else FakeEmbedder()


@pytest.fixture
def app(
    settings: Settings,
    embedder: FakeEmbedder | None,
    google: FakeGoogle,
    google_apis: FakeGoogleApis,
    reader: FakeReader,
    copilot: FakeCopilot,
    channel_apis: FakeChannelApis,
    xero: FakeXero,
):
    migrate(settings.database_url)
    return create_app(
        settings,
        google_oauth=google,  # type: ignore[arg-type]
        google_http=google_apis.client(),
        google_retry=NO_WAIT,
        document_reader=reader,
        copilot_model=copilot,
        channels_http=channel_apis.client(),
        accounting_http=xero.client(),
        embedder=embedder,
    )


@pytest.fixture
def client(app):
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def jobs(client, app):
    """`jobs()` runs every due background job to completion, in the app's own
    event loop (the one TestClient's portal runs requests on)."""
    worker = app.state.runtime.job_worker()

    def run_due(limit: int = 20) -> int:
        async def drain() -> int:
            done = 0
            while done < limit and await worker.run_once():
                done += 1
            return done

        return client.portal.call(drain)

    run_due.worker = worker  # type: ignore[attr-defined]
    return run_due


@pytest.fixture
def db(settings: Settings) -> Callable[[Callable[[AsyncSession], Awaitable[Any]]], Any]:
    """Run a coroutine against the test database, outside the app."""

    def run(fn: Callable[[AsyncSession], Awaitable[Any]]) -> Any:
        async def go() -> Any:
            engine = create_engine(settings.database_url)
            try:
                async with create_session_factory(engine)() as session:
                    result = await fn(session)
                    await session.commit()
                    return result
            finally:
                await engine.dispose()

        return asyncio.run(go())

    return run


class StorageContext:
    """A provisioned spreadsheet plus the parts to build repositories on it."""

    def __init__(self, sheets: SheetsClient, idempotency: IdempotencyStore, org_id: Any, sid: str):
        self.sheets = sheets
        self.idempotency = idempotency
        self.lock = LocalWriteLock()
        self.org_id = org_id
        self.spreadsheet_id = sid

    def repo(self, model: Any, tab: Any, actor: str = "user:test") -> SheetsRepository:
        return SheetsRepository(
            sheets=self.sheets,
            spreadsheet_id=self.spreadsheet_id,
            tab=tab,
            model=model,
            write_lock=self.lock,
            idempotency=self.idempotency,
            actor=actor,
            retry=NO_WAIT,
        )


@pytest.fixture
def storage(client, google, google_apis, settings):
    """Runs `async def scenario(ctx: StorageContext)` against a freshly
    provisioned spreadsheet, outside the HTTP app."""
    import uuid

    org = setup_org(client, google)
    assert client.post(f"{API}/organizations/{org['id']}/spreadsheet").json()["state"] == "ready"
    (sid,) = google_apis.spreadsheets

    def run(scenario):
        async def go():
            engine = create_engine(settings.database_url)
            http = google_apis.client()
            tokens = GoogleAccessTokens(_refresh_token, google.refresh_access_token)
            sheets = SheetsClient(GoogleApi(http, tokens, uuid.uuid4(), NO_WAIT))
            ctx = StorageContext(
                sheets, IdempotencyStore(create_session_factory(engine)), uuid.UUID(org["id"]), sid
            )
            try:
                return await scenario(ctx)
            finally:
                await http.aclose()
                await engine.dispose()

        return asyncio.run(go())

    return run


async def _refresh_token(user_id: Any) -> str:
    return "refresh-1"
