"""HTTP middleware: request IDs, access logging, origin checks, security headers
and request size limits."""

import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.logging import request_id_ctx

REQUEST_ID_HEADER = "X-Request-ID"
logger = logging.getLogger("app.access")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Assigns a request ID (or trusts an incoming one) and logs each request.

    The ID is left in the context if the handler raises, so the outer
    unhandled-exception handler can still report it. Each request runs in its
    own task, so the value cannot leak into other requests.
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = request.headers.get(REQUEST_ID_HEADER) or uuid.uuid4().hex
        request_id_ctx.set(request_id)
        started = time.perf_counter()

        response = await call_next(request)

        response.headers[REQUEST_ID_HEADER] = request_id
        logger.info(
            "%s %s %s",
            request.method,
            request.url.path,
            response.status_code,
            extra={
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                "status": response.status_code,
            },
        )
        return response


UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class OriginCheckMiddleware(BaseHTTPMiddleware):
    """CSRF defence in depth for cookie-authenticated requests.

    SameSite=Lax cookies already stop cross-site form posts. This also rejects
    state-changing requests whose Origin is set but not an allowed frontend
    origin (e.g. a sibling subdomain). Requests without an Origin header come
    from non-browser clients and carry no ambient browser cookies, so they pass.
    """

    def __init__(self, app: object, allowed_origins: list[str]) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._allowed = frozenset(o.rstrip("/") for o in allowed_origins)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        origin = request.headers.get("origin")
        if request.method in UNSAFE_METHODS and origin and origin.rstrip("/") not in self._allowed:
            logger.warning("rejected cross-origin request", extra={"origin": origin})
            return JSONResponse(
                status_code=403,
                content={
                    "error": {
                        "code": "forbidden_origin",
                        "message": "Request origin is not allowed.",
                        "details": {},
                        "request_id": request_id_ctx.get(),
                    }
                },
            )
        return await call_next(request)


# --- Pure ASGI middleware (no BaseHTTPMiddleware: they stream, never buffer) ----------

Scope = dict[str, Any]
Message = dict[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


class SecurityHeadersMiddleware:
    """Headers every API response carries unless the route set its own.

    The API serves JSON and stored documents only, so: no sniffing, no framing
    (the document file route allows the frontend to frame it), no referrer,
    no caching of financial data by browsers or proxies, and HSTS when served
    over HTTPS.
    """

    def __init__(self, app: ASGIApp, *, hsts: bool) -> None:
        self.app = app
        defaults: list[tuple[bytes, bytes]] = [
            (b"x-content-type-options", b"nosniff"),
            (b"referrer-policy", b"no-referrer"),
            (b"cross-origin-opener-policy", b"same-origin"),
            (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
            (b"cache-control", b"no-store"),
        ]
        if hsts:
            defaults.append((b"strict-transport-security", b"max-age=31536000; includeSubDomains"))
        self._defaults = defaults

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        docs = scope["path"].startswith(("/docs", "/openapi.json"))

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                for name, value in self._defaults:
                    if name not in present:
                        headers.append((name, value))
                if not docs and b"content-security-policy" not in present:
                    headers.append(
                        (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'")
                    )
                    if b"x-frame-options" not in present:
                        headers.append((b"x-frame-options", b"DENY"))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


class BodyTooLarge(StarletteHTTPException):
    """An HTTPException, so FastAPI's body parsing re-raises it unchanged (it
    turns other errors into 400) and the error handler renders it as 413."""

    def __init__(self, limit: int) -> None:
        super().__init__(413, f"The request is larger than {_megabytes(limit)} MB.")


class BodySizeLimitMiddleware:
    """Refuses request bodies over a limit with 413, before they are buffered.

    Uploads (multipart) may be as large as MAX_UPLOAD_MB plus framing; every
    other body (JSON, webhooks, forms) is small. Checked against Content-Length
    up front and counted while streaming, for chunked requests.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        upload_bytes: int,
        default_bytes: int = 1024 * 1024,
        wide_uploads: tuple[str, int] | None = None,
    ) -> None:
        self.app = app
        self._upload = upload_bytes + 64 * 1024
        self._default = default_bytes
        # (path prefix, bytes): a form carrying several files at once (D-048).
        self._wide = (wide_uploads[0], wide_uploads[1] + 64 * 1024) if wide_uploads else None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        content_type = headers.get(b"content-type", b"").lower()
        limit = self._upload if content_type.startswith(b"multipart/form-data") else self._default
        if self._wide and limit == self._upload and scope.get("path", "").startswith(self._wide[0]):
            limit = max(limit, self._wide[1])
        declared = headers.get(b"content-length")
        if declared is not None and declared.isdigit() and int(declared) > limit:
            await self._refuse(send, limit)
            return

        received = 0
        started = False

        async def counting_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise BodyTooLarge(limit)
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except BodyTooLarge:
            if not started:
                await self._refuse(send, limit)

    @staticmethod
    async def _refuse(send: Send, limit: int) -> None:
        body = json.dumps(
            {
                "error": {
                    "code": "payload_too_large",
                    "message": f"The request is larger than {_megabytes(limit)} MB.",
                    "details": {"limit_bytes": limit},
                    "request_id": request_id_ctx.get(),
                }
            }
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def _megabytes(limit: int) -> int:
    return max(1, limit // (1024 * 1024))
