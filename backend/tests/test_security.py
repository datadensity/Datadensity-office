import asyncio
import time

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr

from app.core.config import Environment, Settings
from app.core.security import (
    DecryptionError,
    InvalidSignedValue,
    Signer,
    TokenCipher,
    hash_token,
    pkce_pair,
)


def key() -> SecretStr:
    return SecretStr(Fernet.generate_key().decode())


def test_cipher_round_trip_and_rotation():
    old, new = key(), key()
    ciphertext = TokenCipher([old]).encrypt("refresh-token")
    assert "refresh-token" not in ciphertext

    rotated = TokenCipher([new, old])  # new key first: encrypts with new, still reads old
    assert rotated.decrypt(ciphertext) == "refresh-token"
    with pytest.raises(DecryptionError):
        TokenCipher([new]).decrypt(ciphertext)


def test_signer_rejects_tampering_and_expiry():
    signer = Signer(SecretStr("s"), salt="t")
    signed = signer.dumps({"a": 1})
    assert signer.loads(signed, 60) == {"a": 1}
    with pytest.raises(InvalidSignedValue):
        signer.loads(signed + "x", 60)
    with pytest.raises(InvalidSignedValue):
        Signer(SecretStr("other"), salt="t").loads(signed, 60)
    time.sleep(1.1)
    with pytest.raises(InvalidSignedValue):
        signer.loads(signed, 0)


def test_pkce_and_hash():
    verifier, challenge = pkce_pair()
    assert len(verifier) >= 43 and "=" not in challenge
    assert hash_token("a") == hash_token("a") != hash_token("b")


def test_settings_require_secrets_outside_tests():
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(_env_file=None, environment=Environment.DEVELOPMENT)


def test_csv_settings_parse():
    s = Settings(
        _env_file=None,
        environment=Environment.TEST,
        cors_origins="http://a, http://b",
        token_encryption_keys="k1,k2",
    )
    assert s.cors_origins == ["http://a", "http://b"]
    assert [k.get_secret_value() for k in s.token_encryption_keys] == ["k1", "k2"]


def test_settings_load_from_environment(monkeypatch, tmp_path):
    """Comma-separated lists must parse when they come from env vars / .env files."""
    env_file = tmp_path / ".env"
    env_file.write_text(
        "CORS_ORIGINS=http://localhost:3000, https://app.example.com\n"
        "TOKEN_ENCRYPTION_KEYS=k1,k2\n"
        "SECRET_KEY=s\nGOOGLE_CLIENT_ID=id\nGOOGLE_CLIENT_SECRET=secret\n"
        "COOKIE_DOMAIN=\nSENTRY_DSN=\nREDIS_URL=\nANTHROPIC_API_KEY=\n"
    )
    monkeypatch.setenv("ENVIRONMENT", "development")
    s = Settings(_env_file=env_file)
    assert s.cors_origins == ["http://localhost:3000", "https://app.example.com"]
    assert len(s.token_encryption_keys) == 2
    assert s.cookie_domain is None
    # Empty values in an env file mean unset (Render and .env files often leave some empty).
    assert s.sentry_dsn is None and s.redis_url is None and s.anthropic_api_key is None


def _memory_limiter(clock):
    from app.core.rate_limit import MemoryRateLimiter

    return MemoryRateLimiter(clock=clock)


def _redis_limiter(clock, server=None):
    import fakeredis

    from app.core.rate_limit import RedisRateLimiter

    client = fakeredis.FakeAsyncRedis(server=server or fakeredis.FakeServer())
    return RedisRateLimiter(client, clock=clock)


@pytest.mark.parametrize("make", [_memory_limiter, _redis_limiter], ids=["memory", "redis"])
def test_rate_limiter_window_and_retry_after(make):
    from app.core.rate_limit import RateLimited

    async def scenario():
        now = [1000.0]
        limiter = make(lambda: now[0])
        for _ in range(3):
            await limiter.hit("copilot:a", per_minute=3)
        with pytest.raises(RateLimited) as refused:
            await limiter.hit("copilot:a", per_minute=3)
        assert refused.value.headers["Retry-After"] == "61"
        await limiter.hit("copilot:b", per_minute=3)  # someone else is unaffected
        now[0] += 60.5
        await limiter.hit("copilot:a", per_minute=3)  # the window moved on
        limiter.enabled = False
        await limiter.hit("x", per_minute=0)
        await limiter.aclose()

    asyncio.run(scenario())


def test_redis_limits_are_shared_by_instances_and_fail_open():
    import fakeredis

    from app.core.rate_limit import RateLimited

    async def scenario():
        server = fakeredis.FakeServer()
        clock = lambda: 1000.0  # noqa: E731
        one, two = _redis_limiter(clock, server), _redis_limiter(clock, server)
        await one.hit("sign-in:1.2.3.4", per_minute=2)
        await two.hit("sign-in:1.2.3.4", per_minute=2)
        with pytest.raises(RateLimited):  # the second instance sees the first one's hits
            await one.hit("sign-in:1.2.3.4", per_minute=2)
        server.connected = False  # Redis down: let requests through, don't lock people out
        await two.hit("sign-in:1.2.3.4", per_minute=2)

    asyncio.run(scenario())


def test_rate_limit_keys_never_contain_the_session_cookie():
    from starlette.requests import Request

    from app.core.rate_limit import _session_key

    class State:
        settings = type("S", (), {"session_cookie_name": "lp_session"})()

    token = "a-secret-session-token-value-0123456789"
    scope = {
        "type": "http",
        "headers": [(b"cookie", f"lp_session={token}".encode())],
        "app": type("App", (), {"state": State()})(),
        "client": ("1.2.3.4", 1),
    }
    key = _session_key(Request(scope))
    assert key.startswith("s:") and token[:8] not in key


def test_sign_in_is_rate_limited_per_address(client):
    codes = [
        client.get("/api/v1/auth/google/login", follow_redirects=False).status_code
        for _ in range(21)
    ]
    assert codes[:20] == [302] * 20
    assert codes[20] == 429
    last = client.get("/api/v1/auth/google/login", follow_redirects=False)
    assert last.json()["error"]["code"] == "rate_limited" and int(last.headers["retry-after"]) > 0


def test_secrets_are_redacted_from_logs():
    import logging

    from app.core.observability import RedactingFilter, redact

    cases = {
        "Authorization: Bearer ya29.a0AfH6SMBxyz123": "Bearer [redacted]",
        "POST /token?code=4/0AY0e-g7abc&state=s1": "code=[redacted]",
        '{"refresh_token": "1//0gabc", "ok": true}': '"refresh_token": "[redacted]"',
        "key sk-ant-api03-abcdefghijklmnop": "[redacted]",
        "slack xoxb-123456789012-abcdef": "[redacted]",
    }
    for raw, expected in cases.items():
        cleaned = redact(raw)
        assert expected in cleaned, cleaned
        assert "ya29" not in cleaned and "1//0gabc" not in cleaned

    record = logging.LogRecord(
        "x", logging.INFO, "f", 1, "GET %s", ("/cb?access_token=abc123",), None
    )
    record.detail = "client_secret=shh"
    RedactingFilter().filter(record)
    assert record.getMessage() == "GET /cb?access_token=[redacted]"
    assert record.detail == "client_secret=[redacted]"


def test_error_monitoring_sends_no_personal_or_financial_data():
    from app.core.observability import init_error_monitoring, scrub_event, sentry_options

    settings = Settings(_env_file=None, environment=Environment.TEST)
    assert init_error_monitoring(settings) is False  # no DSN: off

    options = sentry_options(
        Settings(
            _env_file=None, environment=Environment.TEST, sentry_dsn=SecretStr("https://k@x/1")
        )
    )
    collect = options["data_collection"]
    assert options["max_request_body_size"] == "never" and collect["http_bodies"] == []
    assert collect["user_info"] is False and collect["cookies"] == {"mode": "off"}
    assert collect["stack_frame_variables"] is False
    assert collect["gen_ai"] == {"inputs": False, "outputs": False}
    event = scrub_event(
        {"message": "refresh failed: refresh_token=abc", "extra": ["Bearer abcdefghij"]}, {}
    )
    assert event == {
        "message": "refresh failed: refresh_token=[redacted]",
        "extra": ["Bearer [redacted]"],
    }


def test_key_rotation_reencrypts_every_stored_token(client, google, db):
    from sqlalchemy import select

    from app.db.models import GoogleCredential
    from app.services.maintenance.keys import reencrypt_all
    from tests.support import setup_org

    setup_org(client, google)  # stores an encrypted Google refresh token
    old = client.app.state.token_cipher

    async def stored(session):
        return (await session.scalars(select(GoogleCredential))).one().encrypted_refresh_token

    before = db(stored)
    new_key = key()
    rotated = TokenCipher([new_key, *client.app.state.settings.token_encryption_keys])

    async def rotate(session):
        return await reencrypt_all(session, rotated)

    assert db(rotate) == 1
    after = db(stored)
    assert after != before and old.decrypt(before) == TokenCipher([new_key]).decrypt(after)
    with pytest.raises(DecryptionError):
        old.decrypt(after)  # the old key alone no longer reads it: it can be removed


def test_hosted_postgres_urls_use_the_async_driver():
    from app.core.config import async_database_url

    assert async_database_url("postgresql://u:p@h:5432/db") == "postgresql+asyncpg://u:p@h:5432/db"
    assert async_database_url("postgres://u:p@h/db?sslmode=require") == (
        "postgresql+asyncpg://u:p@h/db?ssl=require"
    )
    neon = "postgresql://u:p@h/db?sslmode=require&channel_binding=require"
    assert async_database_url(neon) == "postgresql+asyncpg://u:p@h/db?ssl=require"
    kept = "postgresql+asyncpg://u:p@h/db"
    assert async_database_url(kept) == kept
    assert async_database_url("sqlite+aiosqlite:///./x.db") == "sqlite+aiosqlite:///./x.db"
    s = Settings(_env_file=None, environment=Environment.TEST, database_url="postgres://u@h/d")
    assert s.database_url == "postgresql+asyncpg://u@h/d"


def test_one_app_url_sets_every_address():
    s = Settings(_env_file=None, environment=Environment.TEST, app_url="https://lp.onrender.com/")
    assert s.frontend_url == "https://lp.onrender.com"
    assert s.cors_origins == ["https://lp.onrender.com"]
    assert s.public_api_url == "https://lp.onrender.com"
    assert s.google_redirect_uri == "https://lp.onrender.com/api/v1/auth/google/callback"
    assert s.cookie_domain is None  # host-only cookie on the app's own address
    explicit = Settings(
        _env_file=None,
        environment=Environment.TEST,
        app_url="https://lp.onrender.com",
        frontend_url="https://other.example",
    )
    assert explicit.frontend_url == "https://other.example"
