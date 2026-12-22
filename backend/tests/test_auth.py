from urllib.parse import parse_qs, urlparse

from tests.support import API, FRONTEND, identity, sign_in


def test_login_redirects_to_google_with_state_cookie(client, google):
    res = client.get(f"{API}/auth/google/login", follow_redirects=False)
    assert res.status_code == 302
    assert res.headers["location"].startswith("https://accounts.google.test/auth")
    assert "lp_oauth_state" in res.headers["set-cookie"]
    assert google.last_authorization["offline"] is False
    assert google.last_authorization["code_challenge"]


def test_callback_creates_user_and_session(client, google):
    res = sign_in(client, google)
    assert res.status_code == 302
    assert res.headers["location"] == f"{FRONTEND}/dashboard"
    assert "lp_session" in client.cookies

    me = client.get(f"{API}/auth/me").json()
    assert me["user"]["email"] == "ada@example.com"
    assert me["organizations"] == []


def test_session_cookie_is_http_only_and_lax(client, google):
    res = sign_in(client, google)
    session_cookie = next(
        c for c in res.headers.get_list("set-cookie") if c.startswith("lp_session=")
    )
    assert "HttpOnly" in session_cookie and "SameSite=lax" in session_cookie


def test_repeat_login_reuses_user(client, google):
    sign_in(client, google)
    first = client.get(f"{API}/auth/me").json()["user"]["id"]
    sign_in(client, google)
    assert client.get(f"{API}/auth/me").json()["user"]["id"] == first


def test_next_path_is_honoured_but_open_redirects_are_not(client, google):
    start = client.get(
        f"{API}/auth/google/login", params={"next": "/settings"}, follow_redirects=False
    )
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    res = client.get(
        f"{API}/auth/google/callback", params={"code": "ok", "state": state}, follow_redirects=False
    )
    assert res.headers["location"] == f"{FRONTEND}/settings"

    start = client.get(
        f"{API}/auth/google/login", params={"next": "//evil.com"}, follow_redirects=False
    )
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    res = client.get(
        f"{API}/auth/google/callback", params={"code": "ok", "state": state}, follow_redirects=False
    )
    assert res.headers["location"] == f"{FRONTEND}/dashboard"


def test_state_mismatch_is_rejected(client):
    client.get(f"{API}/auth/google/login", follow_redirects=False)
    res = client.get(
        f"{API}/auth/google/callback",
        params={"code": "ok", "state": "forged"},
        follow_redirects=False,
    )
    assert res.headers["location"] == f"{FRONTEND}/login?error=state_mismatch"
    assert "lp_session" not in client.cookies


def test_callback_without_state_cookie_is_rejected(client):
    res = client.get(
        f"{API}/auth/google/callback", params={"code": "ok", "state": "x"}, follow_redirects=False
    )
    assert res.headers["location"] == f"{FRONTEND}/login?error=state_mismatch"


def test_user_cancelling_at_google(client):
    start = client.get(f"{API}/auth/google/login", follow_redirects=False)
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    res = client.get(
        f"{API}/auth/google/callback",
        params={"error": "access_denied", "state": state},
        follow_redirects=False,
    )
    assert res.headers["location"] == f"{FRONTEND}/login?error=access_denied"


def test_google_rejecting_the_code(client):
    start = client.get(f"{API}/auth/google/login", follow_redirects=False)
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    res = client.get(
        f"{API}/auth/google/callback",
        params={"code": "rejected", "state": state},
        follow_redirects=False,
    )
    assert res.headers["location"] == f"{FRONTEND}/login?error=oauth_failed"


def test_unverified_email_is_refused(client, google):
    start = client.get(f"{API}/auth/google/login", follow_redirects=False)
    google.identity = identity("sub-x", "x@example.com", verified=False)
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    res = client.get(
        f"{API}/auth/google/callback", params={"code": "ok", "state": state}, follow_redirects=False
    )
    assert res.headers["location"] == f"{FRONTEND}/login?error=email_unverified"


def test_me_requires_session(client):
    res = client.get(f"{API}/auth/me")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "unauthenticated"


def test_logout_revokes_the_session_server_side(client, google):
    sign_in(client, google)
    token = client.cookies["lp_session"]
    assert client.post(f"{API}/auth/logout").status_code == 204

    client.cookies.set("lp_session", token)  # replaying the old cookie must not work
    assert client.get(f"{API}/auth/me").status_code == 401


def use(client, token: str) -> None:
    """Act as the browser holding this session cookie."""
    client.cookies.clear()
    client.cookies.set("lp_session", token)


def test_sessions_can_be_listed_and_ended(client, google):
    sign_in(client, google)
    laptop = client.cookies["lp_session"]
    sign_in(client, google)  # a second browser
    phone = client.cookies["lp_session"]

    mine = client.get(f"{API}/auth/sessions").json()
    assert len(mine) == 2 and [s["current"] for s in mine].count(True) == 1
    assert mine[0]["device"]  # e.g. "Browser" for the test client

    other = next(s for s in mine if not s["current"])
    assert client.delete(f"{API}/auth/sessions/{other['id']}").status_code == 204
    use(client, laptop)
    assert client.get(f"{API}/auth/me").status_code == 401  # the laptop was signed out

    use(client, phone)
    sign_in(client, google)
    third = client.cookies["lp_session"]
    assert client.post(f"{API}/auth/sessions/sign-out-others").json() == {"ended": 1}
    assert client.get(f"{API}/auth/me").status_code == 200
    use(client, phone)
    assert client.get(f"{API}/auth/me").status_code == 401
    use(client, third)

    # Someone else's session id is never found.
    sign_in(client, google, sub="sub-mallory", email="mallory@example.com")
    assert client.delete(f"{API}/auth/sessions/{mine[0]['id']}").status_code == 404


def test_idle_sessions_end(client, google, db):
    from datetime import timedelta

    from sqlalchemy import update

    from app.db.base import utc_now
    from app.db.models import UserSession

    sign_in(client, google)
    assert client.get(f"{API}/auth/me").status_code == 200

    async def go_idle(session):
        await session.execute(
            update(UserSession).values(last_seen_at=utc_now() - timedelta(hours=73))
        )

    db(go_idle)
    assert client.get(f"{API}/auth/me").status_code == 401


def test_device_names():
    from app.api.schemas.users import describe_device

    chrome_win = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
    )
    safari_ios = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Version/18.0 Safari/604.1"
    assert describe_device(chrome_win) == "Chrome on Windows"
    assert describe_device(safari_ios) == "Safari on iPhone"
    assert describe_device(None) == "Unknown device"
