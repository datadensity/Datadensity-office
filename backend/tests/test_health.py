def test_liveness(client):
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["environment"] == "test"
    assert res.headers["X-Request-ID"]


def test_request_id_is_propagated(client):
    res = client.get("/api/v1/health", headers={"X-Request-ID": "abc123"})
    assert res.headers["X-Request-ID"] == "abc123"


def test_readiness_checks_the_database(client):
    res = client.get("/api/v1/health/ready")
    assert res.status_code == 200
    assert res.json() == {
        "status": "ok",
        "checks": [{"name": "database", "ok": True, "error": None}],
    }


def test_readiness_degraded_when_a_check_fails(app, client):
    async def broken() -> None:
        raise ConnectionError("down")

    app.state.health_service.register("sheets", broken)
    res = client.get("/api/v1/health/ready")
    assert res.status_code == 503
    assert {"name": "sheets", "ok": False, "error": "ConnectionError"} in res.json()["checks"]


def test_security_headers_on_every_response(client):
    for res in (client.get("/api/v1/health"), client.get("/api/v1/nope")):
        assert res.headers["x-content-type-options"] == "nosniff"
        assert res.headers["x-frame-options"] == "DENY"
        assert res.headers["cache-control"] == "no-store"
        assert "frame-ancestors 'none'" in res.headers["content-security-policy"]
        assert res.headers["referrer-policy"] == "no-referrer"
    assert "strict-transport-security" not in res.headers  # plain HTTP in tests


def test_oversized_bodies_are_refused_before_reading(client, settings):
    big = b"x" * (1024 * 1024 + 1)
    res = client.post(
        "/api/v1/auth/logout", content=big, headers={"content-type": "application/json"}
    )
    assert res.status_code == 413 and res.json()["error"]["code"] == "payload_too_large"

    def chunks():  # no Content-Length: counted while the route reads it
        for _ in range(3):
            yield b"x" * (512 * 1024)

    streamed = client.post(
        "/api/v1/organizations", content=chunks(), headers={"content-type": "application/json"}
    )
    assert streamed.status_code == 413

    upload_limit = settings.max_upload_mb * 1024 * 1024
    too_big = client.post(
        "/api/v1/organizations/00000000-0000-0000-0000-000000000000/documents",
        content=b"x" * (upload_limit + 128 * 1024),
        headers={"content-type": "multipart/form-data; boundary=b"},
    )
    assert too_big.status_code == 413
