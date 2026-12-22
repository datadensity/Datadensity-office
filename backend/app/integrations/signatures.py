"""Webhook signature checks: Slack's signing secret and Meta's app secret.

Both are HMAC-SHA256 over the raw request body, compared in constant time.
"""

import hashlib
import hmac
import time

# Slack rejects replays older than five minutes; so do we.
SLACK_MAX_AGE_SECONDS = 300


def slack_signature_valid(
    signing_secret: str,
    *,
    timestamp: str | None,
    body: bytes,
    signature: str | None,
    now: float | None = None,
) -> bool:
    if not signing_secret or not timestamp or not signature:
        return False
    try:
        age = abs((now if now is not None else time.time()) - int(timestamp))
    except ValueError:
        return False
    if age > SLACK_MAX_AGE_SECONDS:
        return False
    base = b"v0:" + timestamp.encode() + b":" + body
    expected = "v0=" + hmac.new(signing_secret.encode(), base, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def slack_signature(signing_secret: str, timestamp: str, body: bytes) -> str:
    """What Slack would send (tests and local tools)."""
    base = b"v0:" + timestamp.encode() + b":" + body
    return "v0=" + hmac.new(signing_secret.encode(), base, hashlib.sha256).hexdigest()


def meta_signature_valid(app_secret: str, *, body: bytes, header: str | None) -> bool:
    """X-Hub-Signature-256: 'sha256=<hex>' of the body, keyed with the app secret."""
    if not app_secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


def meta_signature(app_secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
