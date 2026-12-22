from fastapi import APIRouter

from app.core.errors import NotFoundError


def _mount(app):
    router = APIRouter()

    @router.get("/_test/not-found")
    async def not_found():
        raise NotFoundError("Invoice not found", details={"id": "x"})

    @router.get("/_test/crash")
    async def crash():
        raise RuntimeError("boom")

    app.include_router(router)


def test_app_error_shape(app, client):
    _mount(app)
    res = client.get("/_test/not-found", headers={"X-Request-ID": "rid-1"})
    assert res.status_code == 404
    assert res.json() == {
        "error": {
            "code": "not_found",
            "message": "Invoice not found",
            "details": {"id": "x"},
            "request_id": "rid-1",
        }
    }


def test_unknown_route_uses_error_shape(client):
    res = client.get("/api/v1/nope")
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "not_found"


def test_unexpected_error_hides_internals(app, client):
    _mount(app)
    res = client.get("/_test/crash")
    assert res.status_code == 500
    assert res.json()["error"]["code"] == "internal_error"
    assert "boom" not in res.text
