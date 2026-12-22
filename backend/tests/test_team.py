"""Team management (Phase 7): invitations, roles, removal, the approval policy."""

from datetime import timedelta

from sqlalchemy import update

from app.db.base import utc_now
from app.db.models import Invitation
from tests.support import API, setup_org, sign_in


def as_(client, google, name: str):
    sign_in(client, google, sub=f"sub-{name}", email=f"{name}@example.com")


def roles(client, base) -> dict[str, str]:
    return {m["email"]: m["role"] for m in client.get(f"{base}/members").json()}


def test_invitations_become_memberships_at_sign_in(client, google):
    org = setup_org(client, google, connect=False)
    base = f"{API}/organizations/{org['id']}"
    assert client.post(f"{base}/invitations", json={"email": "bob@example.com"}).status_code == 201
    again = client.post(f"{base}/invitations", json={"email": "BOB@example.com", "role": "ADMIN"})
    assert again.status_code == 201  # renews and updates the one invitation
    (pending,) = client.get(f"{base}/invitations").json()
    assert (pending["email"], pending["role"]) == ("bob@example.com", "ADMIN")
    bad = client.post(f"{base}/invitations", json={"email": "not-an-email"})
    assert bad.status_code == 422
    owner = client.post(f"{base}/invitations", json={"email": "x@example.com", "role": "OWNER"})
    assert owner.status_code == 422

    as_(client, google, "eve")  # not invited
    assert client.get(base).status_code == 404

    as_(client, google, "bob")
    assert client.get(base).json()["role"] == "ADMIN"
    assert client.get(f"{base}/invitations").json() == []  # used up

    dup = client.post(f"{base}/invitations", json={"email": "ada@example.com"})
    assert dup.status_code == 409  # already a member


def test_expired_and_revoked_invitations_do_nothing(client, google, db):
    org = setup_org(client, google, connect=False)
    base = f"{API}/organizations/{org['id']}"
    client.post(f"{base}/invitations", json={"email": "old@example.com"})
    gone = client.post(f"{base}/invitations", json={"email": "gone@example.com"}).json()
    assert client.delete(f"{base}/invitations/{gone['id']}").status_code == 204

    async def expire(session):
        await session.execute(
            update(Invitation)
            .where(Invitation.email == "old@example.com")
            .values(expires_at=utc_now() - timedelta(days=1))
        )

    db(expire)
    for name in ("old", "gone"):
        as_(client, google, name)
        assert client.get(base).status_code == 404


def test_role_rules(client, google):
    org = setup_org(client, google, connect=False)
    base = f"{API}/organizations/{org['id']}"
    client.post(f"{base}/invitations", json={"email": "bob@example.com", "role": "ADMIN"})
    client.post(f"{base}/invitations", json={"email": "max@example.com"})
    as_(client, google, "bob")
    as_(client, google, "max")
    members = {m["email"]: m["user_id"] for m in client.get(f"{base}/members").json()}

    # Members don't manage the team; admins invite members but not admins.
    assert client.post(f"{base}/invitations", json={"email": "z@example.com"}).status_code == 403
    as_(client, google, "bob")
    assert client.post(f"{base}/invitations", json={"email": "z@example.com"}).status_code == 201
    admin_invite = client.post(
        f"{base}/invitations", json={"email": "y@example.com", "role": "ADMIN"}
    )
    assert admin_invite.status_code == 403

    # Only the owner changes roles and the approval policy.
    promote = client.patch(f"{base}/members/{members['max@example.com']}", json={"role": "ADMIN"})
    assert promote.status_code == 403
    version = client.get(base).json()["version"]
    policy = client.patch(base, json={"approvers": "MANAGERS", "version": version})
    assert policy.status_code == 403
    assert client.patch(base, json={"name": "Renamed", "version": version}).status_code == 200

    sign_in(client, google)  # ada, the owner
    version = client.get(base).json()["version"]
    owners_only = client.patch(base, json={"approvers": "OWNERS", "version": version}).json()
    assert (owners_only["approvers"], owners_only["self_approval"]) == ("OWNERS", True)
    res = client.patch(f"{base}/members/{members['max@example.com']}", json={"role": "ADMIN"})
    assert res.status_code == 200 and res.json()["role"] == "ADMIN"
    ada = members["ada@example.com"]
    assert client.patch(f"{base}/members/{ada}", json={"role": "MEMBER"}).status_code == 403


def test_removing_members(client, google):
    org = setup_org(client, google, connect=False)
    base = f"{API}/organizations/{org['id']}"
    team = (("bob", "ADMIN"), ("max", "MEMBER"), ("joe", "MEMBER"))
    for name, role in team:
        client.post(f"{base}/invitations", json={"email": f"{name}@example.com", "role": role})
    for name, _ in team:
        as_(client, google, name)
    ids = {m["email"]: m["user_id"] for m in client.get(f"{base}/members").json()}

    # joe (member) can't remove others, but can leave.
    assert client.delete(f"{base}/members/{ids['max@example.com']}").status_code == 403
    assert client.delete(f"{base}/members/{ids['joe@example.com']}").status_code == 204
    assert client.get(base).status_code == 404

    as_(client, google, "bob")  # admin: members yes, the owner never
    assert client.delete(f"{base}/members/{ids['max@example.com']}").status_code == 204
    assert client.delete(f"{base}/members/{ids['ada@example.com']}").status_code == 403

    sign_in(client, google)
    assert client.delete(f"{base}/members/{ids['bob@example.com']}").status_code == 204
    assert roles(client, base) == {"ada@example.com": "OWNER"}
