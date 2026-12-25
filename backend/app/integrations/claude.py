"""What every Claude call in Datadensity office shares: the client, the refusal
fallback and the mapping of SDK errors to plain messages."""

import anthropic

from app.core.config import Settings

# Server-side fallback: if the model declines for policy reasons, the API
# re-runs the request on its default fallback model inside the same call.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def create_client(settings: Settings) -> anthropic.AsyncAnthropic:
    """One client per process (it pools connections); per-call timeouts are set by callers."""
    key = settings.anthropic_api_key
    return anthropic.AsyncAnthropic(
        api_key=key.get_secret_value() if key else None, timeout=300.0, max_retries=2
    )


def describe_error(exc: Exception) -> tuple[str, bool] | None:
    """(message for people, worth retrying) for an SDK error; None if it is not one."""
    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return "The AI service rejected our credentials. Check ANTHROPIC_API_KEY.", False
    if isinstance(exc, anthropic.BadRequestError):
        return f"The AI service rejected the request: {exc.message}", False
    if isinstance(exc, anthropic.RateLimitError):
        return "The AI service is busy.", True
    if isinstance(exc, anthropic.APIStatusError):
        return f"The AI service failed ({exc.status_code}).", exc.status_code >= 500
    if isinstance(exc, anthropic.APIConnectionError):  # includes timeouts
        return "Could not reach the AI service.", True
    if isinstance(exc, TypeError):
        # The SDK raises this when no credentials are configured at all.
        return "The AI service is not configured. Set ANTHROPIC_API_KEY.", False
    return None
