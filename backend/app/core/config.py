"""Application configuration.

All runtime configuration is read from environment variables (or a local `.env`
file in development). Nothing else in the codebase should read `os.environ`
directly — depend on the app's `Settings` instead.
"""

from enum import StrEnum
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


def _split_csv(value: object) -> object:
    if isinstance(value, str) and not value.strip().startswith("["):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # `SENTRY_DSN=` in an env file means "not set", not an empty secret.
        env_ignore_empty=True,
    )

    # --- App -----------------------------------------------------------------
    app_name: str = "Datadensity office API"
    app_version: str = "0.2.0"
    environment: Environment = Environment.DEVELOPMENT
    api_prefix: str = "/api/v1"
    log_level: str = "INFO"
    log_json: bool = Field(default=False, description="Structured JSON logs (production).")

    # --- Web -----------------------------------------------------------------
    # One public address for the app and the API, when the frontend forwards
    # /api/v1 to this service (Render without a domain, D-041). Unless set
    # explicitly, FRONTEND_URL, CORS_ORIGINS, PUBLIC_API_URL and
    # GOOGLE_REDIRECT_URI are derived from it.
    app_url: str | None = None
    frontend_url: str = "http://localhost:3000"
    # Comma-separated in the environment, e.g. "http://localhost:3000,https://app.x.com"
    # NoDecode: read the raw string and split it ourselves (see _csv) instead of
    # pydantic-settings expecting JSON.
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )

    # --- Platform database (users, organisations, sessions, credentials) ------
    database_url: str = "sqlite+aiosqlite:///./ledgerpilot.db"

    # --- Secrets ---------------------------------------------------------------
    # Signs short-lived values such as the OAuth state cookie.
    secret_key: SecretStr | None = None
    # Comma-separated Fernet keys. The first encrypts; all are tried to decrypt,
    # so keys can be rotated by prepending a new one.
    token_encryption_keys: Annotated[list[SecretStr], NoDecode] = Field(default_factory=list)

    # --- Sessions --------------------------------------------------------------
    session_cookie_name: str = "lp_session"
    # A session ends after SESSION_TTL_DAYS, or sooner after SESSION_IDLE_HOURS unused.
    session_ttl_days: int = 14
    session_idle_hours: int = Field(default=72, ge=1)

    # --- Error monitoring (optional) --------------------------------------------
    # Sentry project DSN. Unset: errors go to the logs only.
    sentry_dsn: SecretStr | None = None
    sentry_traces_sample_rate: float = Field(default=0.0, ge=0.0, le=1.0)

    # --- Abuse limits ----------------------------------------------------------
    # Request limits on sign-in, the copilot, uploads and spreadsheet maintenance
    # (app/core/rate_limit.py). Counted per process, or in Redis when REDIS_URL is
    # set (shared by every API instance; D-038).
    rate_limits_enabled: bool = True
    redis_url: SecretStr | None = None
    # Set to the parent domain in production (e.g. ".example.com") so the
    # frontend host can see the cookie too. Unset = host-only cookie.
    cookie_domain: str | None = None
    cookie_secure: bool | None = Field(
        default=None, description="Defaults to true in production, false otherwise."
    )

    # --- Google OAuth ------------------------------------------------------------
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    google_redirect_uri: str = "http://localhost:8000/api/v1/auth/google/callback"

    # --- Documents and AI (Phase 5) ----------------------------------------------
    # Unset = the SDK's own lookup (ANTHROPIC_API_KEY env var or `ant auth login`).
    anthropic_api_key: SecretStr | None = None
    ai_model: str = "claude-opus-5-5"
    ai_effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"
    max_upload_mb: int = Field(default=10, ge=1, le=25)
    # The copilot answers while a person waits: less thinking than document reading.
    copilot_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"

    # --- Background jobs -----------------------------------------------------------
    # true: the API process also runs the job worker (simplest deployment).
    # false: run `python -m app.worker` separately (scale API and workers apart).
    jobs_in_process: bool = True
    job_poll_seconds: float = Field(default=2.0, gt=0)

    # --- Communication channels (Phase 8; see docs/setup.md) --------------------------
    # Each channel is available only when its app credentials are set.
    # The public HTTPS address of this API, for Slack's redirect and the webhook
    # URLs shown in Settings (a tunnel such as ngrok locally).
    public_api_url: str = "http://localhost:8000"
    gmail_enabled: bool = True  # uses the Google OAuth client above
    gmail_poll_minutes: int = Field(default=5, ge=1, le=60)
    # Company memory (D-056, D-058): email, Slack and WhatsApp messages and documents,
    # kept searchable for the copilot. Search by meaning needs a Voyage AI key
    # (https://dash.voyageai.com); without one, search is by words only.
    mail_memory_enabled: bool = True
    # How many years of past mail and Slack messages are brought in; 0 = all of it.
    memory_history_years: int = Field(default=3, ge=0, le=30)
    # Importing the past pauses when the memory uses this much of the database (the
    # free Supabase plan holds 500 MB in all). New items are always kept.
    memory_max_mb: int = Field(default=350, ge=1)
    voyage_api_key: SecretStr | None = None
    voyage_model: str = "voyage-4-lite"
    slack_client_id: str = ""
    slack_client_secret: SecretStr = SecretStr("")
    slack_signing_secret: SecretStr = SecretStr("")
    whatsapp_app_secret: SecretStr = SecretStr("")
    whatsapp_verify_token: SecretStr = SecretStr("")
    whatsapp_graph_version: str = "v23.0"

    # --- Accounting software (Phase 10; see docs/setup.md) ----------------------------
    # Xero is available when its app credentials are set. The redirect URI to
    # register in Xero is {public_api_url}{api_prefix}/integrations/xero/callback
    # (Xero accepts http://localhost for development).
    xero_client_id: str = ""
    xero_client_secret: SecretStr = SecretStr("")
    xero_scopes: str = (
        "openid profile email offline_access "
        "accounting.invoices accounting.contacts accounting.settings.read"
    )
    accounting_poll_minutes: int = Field(default=15, ge=1, le=240)

    @field_validator("cors_origins", "token_encryption_keys", mode="before")
    @classmethod
    def _csv(cls, value: object) -> object:
        return _split_csv(value)

    @field_validator("database_url")
    @classmethod
    def _async_driver(cls, value: str) -> str:
        return async_database_url(value)

    @field_validator("cookie_domain", "anthropic_api_key", "voyage_api_key", mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        return value or None

    @model_validator(mode="after")
    def _derive_from_app_url(self) -> "Settings":
        if not self.app_url:
            return self
        base = self.app_url.rstrip("/")
        derived = {
            "frontend_url": base,
            "cors_origins": [base],
            "public_api_url": base,
            "google_redirect_uri": f"{base}{self.api_prefix}/auth/google/callback",
        }
        for name, value in derived.items():
            if name not in self.model_fields_set:
                object.__setattr__(self, name, value)
        return self

    @model_validator(mode="after")
    def _require_secrets(self) -> "Settings":
        if self.environment == Environment.TEST:
            return self
        missing = [
            name
            for name, present in {
                "SECRET_KEY": self.secret_key is not None,
                "TOKEN_ENCRYPTION_KEYS": bool(self.token_encryption_keys),
                "GOOGLE_CLIENT_ID": bool(self.google_client_id),
                "GOOGLE_CLIENT_SECRET": bool(self.google_client_secret.get_secret_value()),
            }.items()
            if not present
        ]
        if missing:
            raise ValueError(
                f"Missing required settings: {', '.join(missing)}. "
                "Generate keys with `uv run python -m app.cli keys`; "
                "see docs/development.md."
            )
        return self

    @property
    def is_production(self) -> bool:
        return self.environment == Environment.PRODUCTION

    @property
    def slack_enabled(self) -> bool:
        return bool(
            self.slack_client_id
            and self.slack_client_secret.get_secret_value()
            and self.slack_signing_secret.get_secret_value()
        )

    @property
    def whatsapp_enabled(self) -> bool:
        return bool(
            self.whatsapp_app_secret.get_secret_value()
            and self.whatsapp_verify_token.get_secret_value()
        )

    @property
    def slack_redirect_uri(self) -> str:
        return f"{self.public_api_url.rstrip('/')}{self.api_prefix}/integrations/slack/callback"

    @property
    def xero_enabled(self) -> bool:
        return bool(self.xero_client_id and self.xero_client_secret.get_secret_value())

    @property
    def xero_redirect_uri(self) -> str:
        return f"{self.public_api_url.rstrip('/')}{self.api_prefix}/integrations/xero/callback"

    @property
    def docs_enabled(self) -> bool:
        return not self.is_production

    @property
    def secure_cookies(self) -> bool:
        return self.is_production if self.cookie_secure is None else self.cookie_secure


@lru_cache
def get_settings() -> Settings:
    return Settings()


def async_database_url(url: str) -> str:
    """Hosts such as Render, Supabase and Neon hand out `postgresql://` (or
    `postgres://`) URLs; the app needs the asyncpg driver, which spells
    `sslmode` as `ssl` and has no `channel_binding` option."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+asyncpg://" + url[len(prefix) :]
            break
    if url.startswith("postgresql+asyncpg://") and "?" in url:
        base, query = url.split("?", 1)
        params = [
            p.replace("sslmode=", "ssl=", 1) if p.startswith("sslmode=") else p
            for p in query.split("&")
            if p and not p.startswith("channel_binding=")
        ]
        url = f"{base}?{'&'.join(params)}" if params else base
    return url
