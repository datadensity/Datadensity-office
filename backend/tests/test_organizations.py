import uuid

from sqlalchemy import select

from app.db.models import Membership, Role, User
from tests.support import API, FRONTEND, sign_in

NEW_ORG = {"name": "Acme Labs", "base_currency": "INR", "timezone": "Asia/Kolkata"}


def create_org(client, **overrides):
    return client.post(f"{API}/organizations", json=NEW_ORG | overrides)


def test_create_requires_sign_in(client):
    assert create_org(client).status_code == 401


def test_create_makes_caller_owner(client, google):
    sign_in(client, google)
    res = create_org(client)
    assert res.status_code == 201
    org = res.json()
    assert org["role"] == "OWNER" and org["version"] == 1 and org["spreadsheet_url"] is None

    assert client.get(f"{API}/organizations").json() == [org]
    assert client.get(f"{API}/organizations/{org['id']}").json() == org
    assert client.get(f"{API}/auth/me").json()["organizations"] == [org]


def test_name_is_trimmed(client, google):
    sign_in(client, google)
    assert create_org(client, name="  Acme  ").json()["name"] == "Acme"


def test_invalid_currency_and_timezone_rejected(client, google):
    sign_in(client, google)
    assert create_org(client, base_currency="rupees").status_code == 422
    assert create_org(client, timezone="Mars/Olympus").status_code == 422
    assert create_org(client, name="   ").status_code == 422


def test_other_users_cannot_see_an_organization(client, google):
    sign_in(client, google)
    org_id = create_org(client).json()["id"]

    sign_in(client, google, sub="sub-eve", email="eve@example.com")
    assert client.get(f"{API}/organizations/{org_id}").status_code == 404
    assert client.get(f"{API}/organizations/{org_id}/members").status_code == 404
    assert client.get(f"{API}/organizations").json() == []


def test_update_with_version_check(client, google):
    sign_in(client, google)
    org = create_org(client).json()

    res = client.patch(f"{API}/organizations/{org['id']}", json={"name": "Acme Inc", "version": 1})
    assert res.status_code == 200
    assert res.json()["name"] == "Acme Inc" and res.json()["version"] == 2

    stale = client.patch(f"{API}/organizations/{org['id']}", json={"name": "Stale", "version": 1})
    assert stale.status_code == 409
    assert client.get(f"{API}/organizations/{org['id']}").json()["name"] == "Acme Inc"


def test_members_cannot_update(client, google, db):
    sign_in(client, google)
    org_id = create_org(client).json()["id"]

    sign_in(client, google, sub="sub-bob", email="bob@example.com")

    async def add_bob(s):
        bob = await s.scalar(select(User).where(User.email == "bob@example.com"))
        s.add(Membership(organization_id=uuid.UUID(org_id), user_id=bob.id, role=Role.MEMBER))

    db(add_bob)
    assert client.get(f"{API}/organizations/{org_id}").json()["role"] == "MEMBER"
    res = client.patch(f"{API}/organizations/{org_id}", json={"name": "Hijack", "version": 1})
    assert res.status_code == 403

    members = client.get(f"{API}/organizations/{org_id}/members").json()
    assert [(m["email"], m["role"]) for m in members] == [
        ("ada@example.com", "OWNER"),
        ("bob@example.com", "MEMBER"),
    ]


def test_cross_origin_writes_are_rejected(client, google):
    sign_in(client, google)
    res = client.post(
        f"{API}/organizations", json=NEW_ORG, headers={"Origin": "https://evil.example"}
    )
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "forbidden_origin"

    ok = client.post(f"{API}/organizations", json=NEW_ORG, headers={"Origin": FRONTEND})
    assert ok.status_code == 201
