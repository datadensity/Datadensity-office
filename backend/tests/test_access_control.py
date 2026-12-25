"""Every route, checked for authentication and organisation isolation (plan §11).

Routes are read from the OpenAPI schema, so a route added later is covered
without touching this file. Webhooks and OAuth callbacks are not in the schema;
they are protected by signatures and signed state (test_channels_api.py,
test_auth.py, test_accounting.py).
"""

import re
import uuid

import pytest

from tests.support import API, FRONTEND, NEW_ORG, setup_org, sign_in

# Open to anyone: liveness/readiness, the start of sign-in, and static reference data.
PUBLIC = {
    ("GET", f"{API}/health"),
    ("GET", f"{API}/health/ready"),
    ("GET", f"{API}/health/jobs"),  # counts only, for uptime monitors
    ("GET", f"{API}/auth/google/login"),
    ("GET", f"{API}/reference/finance"),
    # The onboarding form: the secret one-time token in the path is the credential.
    ("GET", f"{API}/join/{{token}}"),
    ("POST", f"{API}/join/{{token}}"),
    # The employee portal's sign-in and PIN reset links (D-049). Its other routes
    # need the portal's own session, which the loop below checks (401).
    ("POST", f"{API}/portal/session"),
    ("GET", f"{API}/portal/pin-reset/{{token}}"),
    ("POST", f"{API}/portal/pin-reset/{{token}}"),
}
# Signing out without a session is harmless and always succeeds.
IDEMPOTENT_WITHOUT_SESSION = {
    ("POST", f"{API}/auth/logout"),
    ("DELETE", f"{API}/portal/session"),
}


@pytest.fixture
def routes(app) -> list[tuple[str, str, dict]]:
    schema = app.openapi()
    return sorted(
        (
            (method.upper(), path, {"operation": operation, "schema": schema})
            for path, operations in schema["paths"].items()
            for method, operation in operations.items()
        ),
        key=lambda r: (r[0], r[1]),
    )


def example(param: dict, schema: dict, organization_id: str) -> str:
    """A valid value for a path or query parameter, so validation passes and
    the request reaches the access checks."""
    if param["name"] == "organization_id":
        return organization_id
    spec = param.get("schema", {})
    if "$ref" in spec:
        spec = schema["components"]["schemas"][spec["$ref"].rsplit("/", 1)[1]]
    if spec.get("enum"):
        return str(spec["enum"][0])
    if spec.get("format") == "uuid":
        return str(uuid.uuid4())
    return "x"


def fill(path: str, info: dict, organization_id: str) -> tuple[str, dict[str, str]]:
    """Concrete URL and required query parameters."""
    params = info["operation"].get("parameters", [])
    values = {p["name"]: example(p, info["schema"], organization_id) for p in params}
    url = re.sub(r"\{([^}]+)\}", lambda m: values.get(m.group(1), str(uuid.uuid4())), path)
    query = {
        p["name"]: values[p["name"]] for p in params if p["in"] == "query" and p.get("required")
    }
    return url, query


def refused(res) -> bool:
    """401/403/404, or, for browser routes, a redirect back to the frontend
    (its sign-in page or an error) rather than on to a provider."""
    if res.status_code in (401, 403, 404):
        return True
    return res.status_code == 302 and res.headers["location"].startswith(FRONTEND)


def send(client, method: str, path: str, info: dict, organization_id: str):
    url, query = fill(path, info, organization_id)
    body = {"json": {}} if method in {"POST", "PUT", "PATCH"} else {}
    return client.request(method, url, params=query, follow_redirects=False, **body)


def test_every_route_needs_a_session(client, routes):
    assert len(routes) > 60  # the schema really lists the API
    open_routes = []
    for method, path, info in routes:
        if (method, path) in PUBLIC | IDEMPOTENT_WITHOUT_SESSION:
            continue
        res = send(client, method, path, info, str(uuid.uuid4()))
        to_login = res.status_code == 302 and res.headers["location"].startswith(
            f"{FRONTEND}/login"
        )
        if res.status_code != 401 and not to_login:
            open_routes.append((method, path, res.status_code))
    assert open_routes == []


def test_no_route_reaches_another_organisation(client, google, routes):
    victim = setup_org(client, google)  # ada's organisation
    # Mallory signs in and has an organisation of her own.
    sign_in(client, google, sub="sub-mallory", email="mallory@example.com")
    assert client.post(f"{API}/organizations", json=NEW_ORG).status_code == 201

    leaks = []
    for method, path, info in routes:
        if "{organization_id}" not in path and "organization_id" not in str(info["operation"]):
            continue
        res = send(client, method, path, info, victim["id"])
        if not refused(res):
            leaks.append((method, path, res.status_code))
    assert leaks == []


def test_organisation_listing_shows_only_your_own(client, google):
    setup_org(client, google)
    sign_in(client, google, sub="sub-mallory", email="mallory@example.com")
    assert client.get(f"{API}/organizations").json() == []
