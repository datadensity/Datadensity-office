"""Application entry point.

Run locally:  uv run uvicorn app.main:create_app --factory --reload

`create_app` is a factory (no module-level app) so importing this module never
reads configuration; tests build apps with their own settings.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2 as httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.copilot.understanding import CopilotModel
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import (
    REQUEST_ID_HEADER,
    BodySizeLimitMiddleware,
    OriginCheckMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
)
from app.core.observability import init_error_monitoring
from app.core.rate_limit import RedisRateLimiter, build_rate_limiter
from app.core.security import Signer
from app.db.session import database_check
from app.documents.extraction import DocumentReader
from app.integrations.google_api import RetryPolicy
from app.integrations.google_oauth import GoogleOAuthClient
from app.mail_memory.text import Embedder
from app.runtime import build_runtime
from app.services.health_service import HealthService
from app.services.hr.onboarding import ONBOARDING_UPLOAD_BYTES

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    google_oauth: GoogleOAuthClient | None = None,
    google_http: httpx.AsyncClient | None = None,
    google_retry: RetryPolicy | None = None,
    document_reader: DocumentReader | None = None,
    copilot_model: CopilotModel | None = None,
    channels_http: httpx.AsyncClient | None = None,
    accounting_http: httpx.AsyncClient | None = None,
    embedder: Embedder | None = None,
) -> FastAPI:
    """Builds the app. The keyword arguments exist so tests can substitute
    Google's, Slack's and Meta's endpoints and the AI models; production
    passes none of them."""
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)
    init_error_monitoring(settings)
    if settings.secret_key is None:
        raise RuntimeError("SECRET_KEY is required")

    runtime = build_runtime(
        settings,
        google_oauth=google_oauth,
        google_http=google_http,
        google_retry=google_retry,
        document_reader=document_reader,
        copilot_model=copilot_model,
        channels_http=channels_http,
        accounting_http=accounting_http,
        embedder=embedder,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "starting %s", settings.app_name, extra={"environment": settings.environment.value}
        )
        stop = asyncio.Event()
        tasks: list[asyncio.Task[None]] = []
        if settings.jobs_in_process:
            tasks.append(asyncio.create_task(runtime.job_worker().run(stop)))
            tasks.extend(asyncio.create_task(p.run(stop)) for p in runtime.pollers())
        yield
        stop.set()
        if tasks:
            await asyncio.gather(*tasks)
        await runtime.aclose()
        await app.state.rate_limiter.aclose()
        logger.info("shut down")

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
    )

    # Long-lived objects, shared by all requests (see api/deps.py).
    app.state.settings = settings
    app.state.runtime = runtime
    app.state.engine = runtime.engine
    app.state.session_factory = runtime.session_factory
    app.state.google_oauth = runtime.google_oauth
    app.state.token_cipher = runtime.token_cipher
    app.state.state_signer = Signer(settings.secret_key, salt="oauth-state")
    app.state.google_workspace = runtime.workspace
    app.state.write_lock = runtime.write_lock
    app.state.idempotency = runtime.idempotency
    app.state.job_queue = runtime.job_queue
    app.state.copilot_model = runtime.copilot_model
    app.state.channels = runtime.channels
    app.state.accounting = runtime.accounting
    app.state.mail_search = runtime.mail_search

    app.state.health_service = HealthService()
    app.state.health_service.register("database", database_check(runtime.engine))
    limiter = build_rate_limiter(
        settings.redis_url.get_secret_value() if settings.redis_url else None,
        enabled=settings.rate_limits_enabled,
    )
    app.state.rate_limiter = limiter
    if isinstance(limiter, RedisRateLimiter):
        app.state.health_service.register("redis", limiter.ping)

    # Added last = runs first. CORS must wrap everything, including rejections;
    # security headers go on every response, errors included. The size limit is
    # innermost: routes read the body straight through it (a BaseHTTPMiddleware
    # in between would wrap its 413 in an ExceptionGroup, which FastAPI turns into 400).
    app.add_middleware(
        BodySizeLimitMiddleware,
        upload_bytes=settings.max_upload_mb * 1024 * 1024,
        # The onboarding form sends up to four 5 MB files together (D-048).
        wide_uploads=(f"{settings.api_prefix}/join/", ONBOARDING_UPLOAD_BYTES),
    )
    app.add_middleware(OriginCheckMiddleware, allowed_origins=settings.cors_origins)
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(SecurityHeadersMiddleware, hsts=settings.secure_cookies)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[REQUEST_ID_HEADER],
    )

    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.api_prefix)
    return app
