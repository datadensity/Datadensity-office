import asyncio
from urllib.parse import parse_qs, urlparse

import httpx2 as httpx
import pytest
from pydantic import SecretStr

from app.core.errors import AuthenticationError
from app.integrations.google_oauth import DRIVE_FILE_SCOPE, LOGIN_SCOPES, GoogleOAuthClient


def make_client(handler) -> GoogleOAuthClient:
    return GoogleOAuthClient(
        "cid",
        SecretStr("secret"),
        "http://localhost:8000/cb",
        http=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


def test_login_url():
    url = make_client(lambda r: None).authorization_url(
        state="st", code_challenge="ch", scopes=LOGIN_SCOPES
    )
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert q["scope"] == "openid email profile"
    assert q["state"] == "st" and q["code_challenge_method"] == "S256"
    assert q["prompt"] == "select_account" and "access_type" not in q


def test_offline_url_forces_consent():
    url = make_client(lambda r: None).authorization_url(
        state="st",
        code_challenge="ch",
        scopes=LOGIN_SCOPES + (DRIVE_FILE_SCOPE,),
        offline=True,
        login_hint="a@b.c",
    )
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert q["access_type"] == "offline" and q["prompt"] == "consent"
    assert q["include_granted_scopes"] == "true" and q["login_hint"] == "a@b.c"


def test_exchange_code_success():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(parse_qs(request.content.decode()))
        return httpx.Response(
            200,
            json={
                "access_token": "at",
                "id_token": "it",
                "refresh_token": "rt",
                "scope": f"openid {DRIVE_FILE_SCOPE}",
                "expires_in": 3599,
            },
        )

    tokens = asyncio.run(make_client(handler).exchange_code("code", "verifier"))
    assert tokens.refresh_token == "rt" and DRIVE_FILE_SCOPE in tokens.scopes
    assert seen["code_verifier"] == ["verifier"] and seen["grant_type"] == ["authorization_code"]


def test_exchange_code_rejected():
    client = make_client(lambda r: httpx.Response(400, json={"error": "invalid_grant"}))
    with pytest.raises(AuthenticationError):
        asyncio.run(client.exchange_code("code", "verifier"))
