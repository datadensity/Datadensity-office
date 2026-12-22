from sqlalchemy import select

from app.db.models import GoogleCredential
from app.integrations.google_oauth import DRIVE_FILE_SCOPE
from tests.support import API, FRONTEND, LOGIN_SCOPES, connect_google, identity, sign_in


def test_status_not_connected(client, google):
    sign_in(client, google)
    assert client.get(f"{API}/integrations/google").json()["connected"] is False


def test_connect_requires_sign_in(client):
    res = client.get(f"{API}/integrations/google/connect", follow_redirects=False)
    assert res.headers["location"] == f"{FRONTEND}/login?next=%2Fintegrations"


def test_connect_requests_offline_drive_access(client, google):
    sign_in(client, google)
    client.get(f"{API}/integrations/google/connect", follow_redirects=False)
    auth = google.last_authorization
    assert auth["offline"] is True
    assert DRIVE_FILE_SCOPE in auth["scopes"]
    assert auth["login_hint"] == "ada@example.com"


def test_connect_stores_encrypted_refresh_token(client, google, db, app):
    sign_in(client, google)
    res = connect_google(client, google)
    assert res.headers["location"] == f"{FRONTEND}/integrations"

    status = client.get(f"{API}/integrations/google").json()
    assert status["connected"] is True and status["google_email"] == "ada@example.com"

    stored = db(lambda s: s.scalar(select(GoogleCredential)))
    assert stored.encrypted_refresh_token != "refresh-1"
    assert app.state.token_cipher.decrypt(stored.encrypted_refresh_token) == "refresh-1"


def test_connect_rejects_unticked_drive_permission(client, google):
    sign_in(client, google)
    res = connect_google(client, google, scopes=LOGIN_SCOPES)
    assert res.headers["location"] == f"{FRONTEND}/integrations?error=scope_denied"
    assert client.get(f"{API}/integrations/google").json()["connected"] is False


def test_connect_rejects_a_different_google_account(client, google):
    sign_in(client, google)
    start = client.get(f"{API}/integrations/google/connect", follow_redirects=False)
    google.identity = identity("someone-else", "other@example.com")
    google.scopes = LOGIN_SCOPES | {DRIVE_FILE_SCOPE}
    google.refresh_token = "refresh-x"
    from urllib.parse import parse_qs, urlparse

    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    res = client.get(
        f"{API}/auth/google/callback", params={"code": "ok", "state": state}, follow_redirects=False
    )
    assert res.headers["location"] == f"{FRONTEND}/integrations?error=wrong_account"


def test_connect_without_refresh_token_fails_cleanly(client, google):
    sign_in(client, google)
    res = connect_google(client, google, refresh_token=None)
    assert res.headers["location"] == f"{FRONTEND}/integrations?error=no_refresh_token"


def test_disconnect_revokes_at_google_and_deletes(client, google, db):
    sign_in(client, google)
    connect_google(client, google)
    assert client.delete(f"{API}/integrations/google").status_code == 204
    assert google.revoked == ["refresh-1"]
    assert client.get(f"{API}/integrations/google").json()["connected"] is False
    assert db(lambda s: s.scalar(select(GoogleCredential))) is None


def test_connect_errors_return_to_the_page_that_started_the_flow(client, google):
    sign_in(client, google)
    google.scopes = LOGIN_SCOPES  # Drive permission unticked
    start = client.get(
        f"{API}/integrations/google/connect", params={"next": "/onboarding"}, follow_redirects=False
    )
    from urllib.parse import parse_qs, urlparse

    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    res = client.get(
        f"{API}/auth/google/callback", params={"code": "ok", "state": state}, follow_redirects=False
    )
    assert res.headers["location"] == f"{FRONTEND}/onboarding?error=scope_denied"
