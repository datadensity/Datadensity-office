"""Secrets out of logs, and optional error monitoring (plan §11).

- `RedactingFilter` masks credentials in every log record (bearer tokens,
  OAuth codes and tokens in URLs, API keys), whatever logged them: our code,
  httpx's request lines, or a provider's error message.
- `init_error_monitoring` sends unhandled errors to Sentry when SENTRY_DSN is
  set. It sends no request bodies (financial data), cookies, user identities,
  local variables or AI prompts and answers, and redacts every message.
"""

import logging
import re
from typing import Any

from app.core.config import Settings

logger = logging.getLogger(__name__)

MASK = "[redacted]"

_PATTERNS = [
    # Authorization: Bearer <token>
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 " + MASK),
    # key=value in URLs, forms and messages
    (
        re.compile(
            r"(?i)\b(access_token|refresh_token|id_token|client_secret|code|token|"
            r"api_key|apikey|password|secret|signature)=([^&\s\"']+)"
        ),
        r"\1=" + MASK,
    ),
    # "key": "value" in JSON
    (
        re.compile(
            r"(?i)\"(access_token|refresh_token|id_token|client_secret|password|secret)\""
            r"\s*:\s*\"[^\"]*\""
        ),
        r'"\1": "' + MASK + '"',
    ),
    # Anthropic, Slack and Meta style keys
    (re.compile(r"\bsk-ant-[A-Za-z0-9_-]{10,}"), MASK),
    (re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}"), MASK),
    (re.compile(r"\bEAA[A-Za-z0-9]{20,}"), MASK),
]


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFilter(logging.Filter):
    """Rewrites the formatted message and string extras of each record."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 — a broken format string still gets logged
            message = str(record.msg)
        cleaned = redact(message)
        if cleaned != message or record.args:
            record.msg, record.args = cleaned, None
        for key, value in list(record.__dict__.items()):
            if isinstance(value, str) and key not in ("msg", "name", "levelname", "pathname"):
                record.__dict__[key] = redact(value)
        return True


def sentry_options(settings: Settings) -> dict[str, Any]:
    """Everything passed to sentry_sdk.init, kept pure for tests."""
    return {
        "dsn": settings.sentry_dsn.get_secret_value() if settings.sentry_dsn else None,
        "environment": settings.environment.value,
        "release": f"ledgerpilot@{settings.app_version}",
        "traces_sample_rate": settings.sentry_traces_sample_rate,
        "max_request_body_size": "never",
        "data_collection": {
            "user_info": False,
            "cookies": {"mode": "off"},
            "http_headers": {
                "request": {
                    "mode": "denylist",
                    "terms": ["cookie", "signature", "x-hub", "x-slack"],
                }
            },
            "http_bodies": [],
            "url_query_params": {"mode": "denylist", "terms": ["code", "state"]},
            "gen_ai": {"inputs": False, "outputs": False},
            "stack_frame_variables": False,
            "database_query_data": False,
        },
        "before_send": scrub_event,
    }


def scrub_event(event: dict[str, Any], hint: dict[str, Any]) -> dict[str, Any]:
    """Last line of defence: redact every string in the event."""
    return _scrub(event)


def _scrub(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    return value


def init_error_monitoring(settings: Settings) -> bool:
    """Starts Sentry if SENTRY_DSN is set. Returns whether it did."""
    if settings.sentry_dsn is None:
        return False
    import sentry_sdk

    sentry_sdk.init(**sentry_options(settings))
    logger.info("error monitoring on", extra={"environment": settings.environment.value})
    return True
