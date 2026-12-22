import asyncio
import uuid

import httpx2 as httpx
import pytest

from app.integrations.google_api import (
    GoogleAccessTokens,
    GoogleApi,
    GoogleNotFound,
    GooglePermissionDenied,
    GoogleReauthRequired,
    GoogleTransientError,
    RetryPolicy,
)
from app.storage.locks import LocalWriteLock, LockTimeout, advisory_key

NO_WAIT = RetryPolicy(max_attempts=3, base_delay=0, max_delay=0)
USER = uuid.uuid4()


class Tokens:
    def __init__(self, dead: bool = False):
        self.minted = 0
        self.revoked: list[uuid.UUID] = []
        self.dead = dead

    async def load(self, user_id):
        return "refresh"

    async def refresh(self, refresh_token):
        if self.dead:
            raise GoogleReauthRequired("expired")
        self.minted += 1
        return f"access-{self.minted}", 3600

    async def on_revoked(self, user_id):
        self.revoked.append(user_id)


def api(handler, tokens: Tokens | None = None) -> tuple[GoogleApi, Tokens]:
    tokens = tokens or Tokens()
    cache = GoogleAccessTokens(tokens.load, tokens.refresh, tokens.on_revoked)
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GoogleApi(http, cache, USER, NO_WAIT), tokens


def scripted(*responses):
    """Returns the given responses in order; records the auth headers seen."""
    seen: list[str] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["authorization"])
        return queue.pop(0)

    return handler, seen


def run(coro):
    return asyncio.run(coro)


def test_access_token_is_cached():
    handler, seen = scripted(httpx.Response(200, json={}), httpx.Response(200, json={}))
    client, tokens = api(handler)
    run(client.request("GET", "https://x/a"))
    run(client.request("GET", "https://x/b"))
    assert tokens.minted == 1 and seen == ["Bearer access-1", "Bearer access-1"]


def test_401_mints_a_new_token_once():
    handler, seen = scripted(httpx.Response(401), httpx.Response(200, json={"ok": 1}))
    client, tokens = api(handler)
    assert run(client.request("GET", "https://x")) == {"ok": 1}
    assert seen == ["Bearer access-1", "Bearer access-2"]


def test_persistent_401_means_reconnect():
    handler, _ = scripted(httpx.Response(401), httpx.Response(401))
    client, _ = api(handler)
    with pytest.raises(GoogleReauthRequired):
        run(client.request("GET", "https://x"))


def test_revoked_grant_triggers_cleanup_hook():
    handler, _ = scripted()
    client, tokens = api(handler, Tokens(dead=True))
    with pytest.raises(GoogleReauthRequired):
        run(client.request("GET", "https://x"))
    assert tokens.revoked == [USER]


def test_transient_errors_retry_then_give_up():
    handler, seen = scripted(
        httpx.Response(503),
        httpx.Response(429, headers={"Retry-After": "0"}),
        httpx.Response(200, json={}),
    )
    client, _ = api(handler)
    run(client.request("GET", "https://x"))
    assert len(seen) == 3

    handler, seen = scripted(*[httpx.Response(500)] * 3)
    client, _ = api(handler)
    with pytest.raises(GoogleTransientError):
        run(client.request("GET", "https://x"))
    assert len(seen) == 3  # max_attempts


def test_non_idempotent_requests_are_not_retried():
    handler, seen = scripted(httpx.Response(503))
    client, _ = api(handler)
    with pytest.raises(GoogleTransientError):
        run(client.request("POST", "https://x", retry=False))
    assert len(seen) == 1


def test_403_rate_limit_is_transient_but_other_403_is_not():
    rate_limited = httpx.Response(
        403, json={"error": {"errors": [{"reason": "userRateLimitExceeded"}]}}
    )
    handler, seen = scripted(rate_limited, httpx.Response(200, json={}))
    client, _ = api(handler)
    run(client.request("GET", "https://x"))
    assert len(seen) == 2

    handler, _ = scripted(httpx.Response(403, json={"error": {"message": "no access"}}))
    client, _ = api(handler)
    with pytest.raises(GooglePermissionDenied):
        run(client.request("GET", "https://x"))


def test_404_is_not_found():
    handler, _ = scripted(httpx.Response(404))
    client, _ = api(handler)
    with pytest.raises(GoogleNotFound):
        run(client.request("GET", "https://x"))


def test_retry_policy_backoff_is_bounded():
    policy = RetryPolicy(base_delay=0.5, max_delay=8)
    assert all(0.25 <= policy.delay(0) <= 0.5 for _ in range(20))
    assert all(policy.delay(10) <= 8 for _ in range(20))
    assert policy.delay(3, retry_after=2) == 2


def test_local_write_lock_serialises_and_times_out():
    async def scenario():
        lock = LocalWriteLock(timeout=0.05)
        org = uuid.uuid4()
        order: list[str] = []

        async def writer(name: str):
            async with lock(org):
                order.append(f"{name}-in")
                await asyncio.sleep(0.01)
                order.append(f"{name}-out")

        await asyncio.gather(writer("a"), writer("b"))
        assert order in (["a-in", "a-out", "b-in", "b-out"], ["b-in", "b-out", "a-in", "a-out"])

        async def other_task():
            async with lock(org):
                pass

        async with lock(org):
            async with lock(org):  # re-entrant within the same task
                order.append("nested")
            with pytest.raises(LockTimeout):  # but another task must wait
                await asyncio.create_task(other_task())
        assert order[-1] == "nested"
        await other_task()  # released after the outer block, despite the nesting
        async with lock(uuid.uuid4()):  # other organisations are independent
            pass

    run(scenario())


def test_advisory_key_is_stable_and_signed_64_bit():
    org = uuid.UUID("12345678-1234-5678-1234-567812345678")
    assert advisory_key(org) == advisory_key(org)
    assert -(2**63) <= advisory_key(org) < 2**63
