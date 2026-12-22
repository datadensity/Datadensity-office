"""Google OAuth 2.0 / OpenID Connect client.

The only module that talks to Google's auth endpoints. Uses the authorization
code flow with PKCE. ID tokens are verified against Google's published keys
(signature, audience, issuer, expiry) before any identity is trusted.
"""

import asyncio
import logging
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx2 as httpx
import jwt
from pydantic import SecretStr

from app.core.errors import AuthenticationError, ExternalServiceError
from app.integrations.google_api import GoogleReauthRequired

logger = logging.getLogger(__name__)

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = {"https://accounts.google.com", "accounts.google.com"}

LOGIN_SCOPES = ("openid", "email", "profile")
DRIVE_FILE_SCOPE = "https://www.googleapis.com/auth/drive.file"


@dataclass(frozen=True)
class TokenResponse:
    access_token: str
    id_token: str | None
    refresh_token: str | None
    scopes: frozenset[str]
    expires_in: int


@dataclass(frozen=True)
class GoogleIdentity:
    sub: str
    email: str
    email_verified: bool
    name: str | None
    picture: str | None


class GoogleOAuthClient:
    def __init__(
        self,
        client_id: str,
        client_secret: SecretStr,
        redirect_uri: str,
        http: httpx.AsyncClient | None = None,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._http = http or httpx.AsyncClient(timeout=10.0)
        self._jwks = jwt.PyJWKClient(JWKS_URL, cache_keys=True, lifespan=3600)

    async def aclose(self) -> None:
        await self._http.aclose()

    def authorization_url(
        self,
        *,
        state: str,
        code_challenge: str,
        scopes: tuple[str, ...],
        offline: bool = False,
        login_hint: str | None = None,
    ) -> str:
        params = {
            "client_id": self._client_id,
            "redirect_uri": self._redirect_uri,
            "response_type": "code",
            "scope": " ".join(scopes),
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "include_granted_scopes": "true",
        }
        if offline:
            # prompt=consent guarantees a refresh token, even on re-connect.
            params |= {"access_type": "offline", "prompt": "consent"}
        else:
            params["prompt"] = "select_account"
        if login_hint:
            params["login_hint"] = login_hint
        return f"{AUTHORIZE_URL}?{urlencode(params)}"

    async def exchange_code(self, code: str, code_verifier: str) -> TokenResponse:
        try:
            res = await self._http.post(
                TOKEN_URL,
                data={
                    "code": code,
                    "client_id": self._client_id,
                    "client_secret": self._client_secret.get_secret_value(),
                    "redirect_uri": self._redirect_uri,
                    "grant_type": "authorization_code",
                    "code_verifier": code_verifier,
                },
            )
        except httpx.HTTPError as exc:
            raise ExternalServiceError("Could not reach Google") from exc

        if res.status_code != 200:
            # Body holds only an error code/description, never tokens.
            logger.warning("google token exchange failed", extra={"status": res.status_code})
            raise AuthenticationError("Google rejected the sign-in request")

        body = res.json()
        return TokenResponse(
            access_token=body["access_token"],
            id_token=body.get("id_token"),
            refresh_token=body.get("refresh_token"),
            scopes=frozenset(body.get("scope", "").split()),
            expires_in=int(body.get("expires_in", 0)),
        )

    async def refresh_access_token(self, refresh_token: str) -> tuple[str, int]:
        """Mint a short-lived access token from a stored refresh token."""
        try:
            res = await self._http.post(
                TOKEN_URL,
                data={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret.get_secret_value(),
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
            )
        except httpx.HTTPError as exc:
            raise ExternalServiceError("Could not reach Google") from exc

        if res.status_code == 400 and res.json().get("error") == "invalid_grant":
            # Revoked by the user, expired (7 days in Testing mode), or password changed.
            raise GoogleReauthRequired("Google access has expired. Reconnect Google Drive.")
        if res.status_code != 200:
            logger.warning("google token refresh failed", extra={"status": res.status_code})
            raise ExternalServiceError("Google token refresh failed")
        body = res.json()
        return body["access_token"], int(body.get("expires_in", 3600))

    async def verify_id_token(self, id_token: str) -> GoogleIdentity:
        try:
            # Key fetch is blocking (cached for an hour); keep it off the event loop.
            signing_key = await asyncio.to_thread(self._jwks.get_signing_key_from_jwt, id_token)
            claims = jwt.decode(
                id_token,
                signing_key.key,
                algorithms=["RS256"],
                audience=self._client_id,
                options={"require": ["iss", "sub", "aud", "exp", "iat"]},
                leeway=30,
            )
        except jwt.PyJWKClientConnectionError as exc:
            raise ExternalServiceError("Could not fetch Google signing keys") from exc
        except jwt.PyJWTError as exc:
            raise AuthenticationError("Invalid Google identity token") from exc

        if claims.get("iss") not in ISSUERS:
            raise AuthenticationError("Invalid Google identity token issuer")

        return GoogleIdentity(
            sub=claims["sub"],
            email=claims.get("email", ""),
            email_verified=bool(claims.get("email_verified")),
            name=claims.get("name"),
            picture=claims.get("picture"),
        )

    async def revoke(self, token: str) -> None:
        """Best effort: a token that is already invalid is fine."""
        try:
            await self._http.post(REVOKE_URL, data={"token": token})
        except httpx.HTTPError:
            logger.warning("google token revoke failed")
