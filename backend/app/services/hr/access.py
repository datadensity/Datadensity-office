"""Onboarding links (D-048): random tokens, stored as SHA-256 only."""

import hashlib
import secrets
from datetime import timedelta

LINK_TTL = timedelta(hours=24)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def join_url(frontend_url: str, token: str) -> str:
    return f"{frontend_url.rstrip('/')}/join/{token}"
