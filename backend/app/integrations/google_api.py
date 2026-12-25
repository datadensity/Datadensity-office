"""Authenticated, retrying access to Google REST APIs (Sheets, Drive).

- Access tokens are minted from the user's stored refresh token and cached in
  memory until shortly before they expire.
- Transient failures (429, 5xx, network) are retried with exponential backoff
  and jitter, honouring Retry-After. Callers can opt out for non-idempotent
  requests and handle the ambiguity themselves (see SheetsRepository).
- A revoked grant surfaces as `GoogleReauthRequired`, so the UI can ask the
  user to reconnect instead of showing a generic failure.
"""

import asyncio
import logging
import random
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2 as httpx
from fastapi import status

from app.core.errors import AppError, ExternalServiceError

logger = logging.getLogger(__name__)

TRANSIENT_STATUSES = frozenset({429, 500, 502, 503, 504})
RATE_LIMIT_REASONS = frozenset({"rateLimitExceeded", "userRateLimitExceeded"})


class GoogleReauthRequired(AppError):
    """The user's Google grant is missing or was revoked; they must reconnect."""

    status_code = status.HTTP_409_CONFLICT
    code = "google_reauth_required"


class GoogleApiError(ExternalServiceError):
    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message, details={"google_status": status_code})
        self.google_status = status_code


class GoogleTransientError(GoogleApiError):
    """Retries were exhausted, or retrying was not allowed."""


class GoogleNotFound(GoogleApiError):
    pass


class GooglePermissionDenied(GoogleApiError):
    pass


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 5
    base_delay: float = 0.5
    max_delay: float = 8.0

    def delay(self, attempt: int, retry_after: float | None = None) -> float:
        if retry_after is not None:
            return min(retry_after, self.max_delay)
        backoff = min(self.max_delay, self.base_delay * (2**attempt))
        return backoff * (0.5 + random.random() / 2)  # jitter: 50–100%


# --- Access tokens ---------------------------------------------------------------------

RefreshAccessToken = Callable[[str], Awaitable[tuple[str, int]]]
"""refresh_token -> (access_token, expires_in_seconds); raises GoogleReauthRequired."""

LoadRefreshToken = Callable[[uuid.UUID], Awaitable[str]]
"""user_id -> decrypted refresh token; raises GoogleReauthRequired if absent."""


class GoogleAccessTokens:
    """Per-process cache of short-lived access tokens, keyed by user."""

    EXPIRY_MARGIN = timedelta(seconds=60)

    def __init__(
        self,
        load_refresh_token: LoadRefreshToken,
        refresh: RefreshAccessToken,
        on_revoked: Callable[[uuid.UUID], Awaitable[None]] | None = None,
    ) -> None:
        self._load = load_refresh_token
        self._refresh = refresh
        self._on_revoked = on_revoked
        self._cache: dict[uuid.UUID, tuple[str, datetime]] = {}
        self._locks: dict[uuid.UUID, asyncio.Lock] = {}

    async def get(self, user_id: uuid.UUID) -> str:
        cached = self._cache.get(user_id)
        if cached and cached[1] - self.EXPIRY_MARGIN > datetime.now(UTC):
            return cached[0]
        lock = self._locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            cached = self._cache.get(user_id)
            if cached and cached[1] - self.EXPIRY_MARGIN > datetime.now(UTC):
                return cached[0]
            try:
                token, expires_in = await self._refresh(await self._load(user_id))
            except GoogleReauthRequired:
                if self._on_revoked is not None:
                    await self._on_revoked(user_id)
                raise
            self._cache[user_id] = (token, datetime.now(UTC) + timedelta(seconds=expires_in))
            return token

    def invalidate(self, user_id: uuid.UUID) -> None:
        self._cache.pop(user_id, None)


# --- Requests -------------------------------------------------------------------------


class GoogleApi:
    """Google REST calls made on behalf of one user."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        tokens: GoogleAccessTokens,
        user_id: uuid.UUID,
        retry: RetryPolicy | None = None,
    ) -> None:
        self._http = http
        self._tokens = tokens
        self._user_id = user_id
        self._retry = retry or RetryPolicy()

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | list[tuple[str, str]] | None = None,
        json: Any = None,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
        retry: bool = True,
    ) -> dict[str, Any]:
        """A JSON API call; returns the decoded body ({} if empty)."""
        res = await self.send(
            method, url, params=params, json=json, content=content, headers=headers, retry=retry
        )
        return res.json() if res.content else {}

    async def download(
        self, url: str, *, params: dict[str, Any] | None = None, max_bytes: int | None = None
    ) -> bytes:
        """A binary GET (file contents). Idempotent, so retried."""
        res = await self.send("GET", url, params=params)
        if max_bytes is not None and len(res.content) > max_bytes:
            raise GoogleApiError("The file is larger than allowed", status_code=res.status_code)
        return res.content

    async def send(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | list[tuple[str, str]] | None = None,
        json: Any = None,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
        retry: bool = True,
    ) -> httpx.Response:
        """The request with auth, retries and error mapping; a 2xx response."""
        reauthed = False
        attempt = 0
        while True:
            token = await self._tokens.get(self._user_id)
            try:
                res = await self._http.request(
                    method,
                    url,
                    params=params,
                    json=json,
                    content=content,
                    headers={**(headers or {}), "Authorization": f"Bearer {token}"},
                )
            except httpx.TransportError as exc:
                if retry and attempt + 1 < self._retry.max_attempts:
                    await self._sleep(attempt, None, f"network error: {type(exc).__name__}")
                    attempt += 1
                    continue
                raise GoogleTransientError("Could not reach Google") from exc

            if res.status_code == 401 and not reauthed:
                # Token expired or revoked mid-flight: mint a new one once.
                self._tokens.invalidate(self._user_id)
                reauthed = True
                continue

            if self._is_transient(res):
                if retry and attempt + 1 < self._retry.max_attempts:
                    await self._sleep(attempt, _retry_after(res), f"status {res.status_code}")
                    attempt += 1
                    continue
                raise GoogleTransientError(
                    "Google is temporarily unavailable", status_code=res.status_code
                )

            if res.status_code == 401:
                raise GoogleReauthRequired("Google access was revoked. Reconnect Google Drive.")
            if res.status_code == 404:
                raise GoogleNotFound("Google file not found", status_code=404)
            if res.status_code == 403:
                raise GooglePermissionDenied(
                    "Datadensity office does not have access to this Google file", status_code=403
                )
            if res.status_code >= 400:
                logger.warning(
                    "google api error",
                    extra={"status": res.status_code, "google_message": _error_message(res)},
                )
                raise GoogleApiError(
                    f"Google rejected the request: {_error_message(res)}",
                    status_code=res.status_code,
                )
            return res

    def _is_transient(self, res: httpx.Response) -> bool:
        if res.status_code in TRANSIENT_STATUSES:
            return True
        # Sheets reports some per-user quota errors as 403.
        return res.status_code == 403 and _error_reason(res) in RATE_LIMIT_REASONS

    async def _sleep(self, attempt: int, retry_after: float | None, why: str) -> None:
        delay = self._retry.delay(attempt, retry_after)
        logger.info("retrying google request", extra={"reason": why, "delay_s": round(delay, 2)})
        await asyncio.sleep(delay)


def _json(res: httpx.Response) -> dict[str, Any]:
    try:
        body = res.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _error_message(res: httpx.Response) -> str:
    return str(_json(res).get("error", {}).get("message", res.reason_phrase))


def _error_reason(res: httpx.Response) -> str | None:
    errors = _json(res).get("error", {}).get("errors") or [{}]
    return errors[0].get("reason")


def _retry_after(res: httpx.Response) -> float | None:
    value = res.headers.get("retry-after")
    try:
        return float(value) if value else None
    except ValueError:
        return None
