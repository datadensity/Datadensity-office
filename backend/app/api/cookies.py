"""Cookie writing, in one place so every cookie gets the same security flags."""

from fastapi import Response

from app.core.config import Settings

OAUTH_STATE_COOKIE = "lp_oauth_state"
# Only sent to the OAuth endpoints, never to the rest of the API.
OAUTH_STATE_PATH_SUFFIX = "/auth/google"


def _common(settings: Settings) -> dict[str, object]:
    return {
        "httponly": True,
        "secure": settings.secure_cookies,
        "samesite": "lax",
        "domain": settings.cookie_domain,
    }


def set_session_cookie(response: Response, settings: Settings, token: str) -> None:
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=settings.session_ttl_days * 86_400,
        path="/",
        **_common(settings),  # type: ignore[arg-type]
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(settings.session_cookie_name, path="/", **_common(settings))  # type: ignore[arg-type]


def set_oauth_state_cookie(response: Response, settings: Settings, value: str) -> None:
    response.set_cookie(
        OAUTH_STATE_COOKIE,
        value,
        max_age=600,
        path=settings.api_prefix + OAUTH_STATE_PATH_SUFFIX,
        # Host-only: the callback is always served by this backend host.
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
    )


def clear_oauth_state_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        OAUTH_STATE_COOKIE,
        path=settings.api_prefix + OAUTH_STATE_PATH_SUFFIX,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
    )


PORTAL_COOKIE = "lp_portal"
# Sent only to the employee portal's endpoints (D-049), never to the rest of the API.
PORTAL_PATH_SUFFIX = "/portal"


def set_portal_cookie(response: Response, settings: Settings, token: str, max_age: int) -> None:
    response.set_cookie(
        PORTAL_COOKIE,
        token,
        max_age=max_age,
        path=settings.api_prefix + PORTAL_PATH_SUFFIX,
        **_common(settings),  # type: ignore[arg-type]
    )


def clear_portal_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        PORTAL_COOKIE,
        path=settings.api_prefix + PORTAL_PATH_SUFFIX,
        **_common(settings),  # type: ignore[arg-type]
    )
