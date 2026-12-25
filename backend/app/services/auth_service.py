"""Google OAuth flows: signing in, connecting Google Drive/Sheets, and
connecting a Gmail mailbox to an organisation (Phase 8).

Both flows share one callback URL. Which flow a callback belongs to, where to
send the user afterwards, and the PKCE verifier travel in a signed, short-lived
cookie set when the flow starts. The `state` parameter must match it, which
stops forged callbacks (CSRF) and replayed codes.

Failures are reported as `OAuthError(code)`; the API layer redirects the browser
to the frontend with `?error=<code>` because the user is mid-redirect, not
calling the API.
"""

import logging
import secrets
import uuid
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AuthenticationError, ExternalServiceError
from app.core.security import InvalidSignedValue, Signer, new_token, pkce_pair
from app.db.base import utc_now
from app.db.models import User
from app.integrations.gmail import GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE
from app.integrations.google_oauth import (
    DRIVE_FILE_SCOPE,
    LOGIN_SCOPES,
    GoogleIdentity,
    GoogleOAuthClient,
)
from app.services.google_credential_service import GoogleCredentialService
from app.services.organization_service import OrganizationService
from app.services.session_service import SessionService

logger = logging.getLogger(__name__)

STATE_MAX_AGE_SECONDS = 600


class OAuthPurpose(StrEnum):
    LOGIN = "login"
    CONNECT_GOOGLE = "connect_google"
    CONNECT_GMAIL = "connect_gmail"


class OAuthErrorCode(StrEnum):
    ACCESS_DENIED = "access_denied"  # user pressed Cancel at Google
    STATE_MISMATCH = "state_mismatch"  # expired, tampered or replayed flow
    EMAIL_UNVERIFIED = "email_unverified"
    WRONG_ACCOUNT = "wrong_account"  # connected a different Google account
    SCOPE_DENIED = "scope_denied"  # unticked the Drive permission
    NO_REFRESH_TOKEN = "no_refresh_token"
    SESSION_REQUIRED = "session_required"
    OAUTH_FAILED = "oauth_failed"  # anything else


class OAuthError(Exception):
    def __init__(self, code: OAuthErrorCode) -> None:
        super().__init__(code.value)
        self.code = code


LOGIN_PAGE = "/login"


def error_page(flow: "FlowState | None") -> str:
    """Where the browser lands when a flow fails: the login page for sign-in
    (or an unreadable flow), otherwise back to the page that started it."""
    if flow is None or flow.purpose == OAuthPurpose.LOGIN:
        return LOGIN_PAGE
    return flow.next_path


def safe_next_path(value: str | None, default: str) -> str:
    """Only same-site relative paths; blocks open redirects like //evil.com."""
    if value and value.startswith("/") and not value.startswith(("//", "/\\")):
        return value
    return default


@dataclass(frozen=True)
class OAuthStart:
    authorization_url: str
    state_cookie: str


@dataclass(frozen=True)
class FlowState:
    purpose: OAuthPurpose
    next_path: str
    verifier: str
    user_id: uuid.UUID | None
    organization_id: uuid.UUID | None = None  # CONNECT_GMAIL: the mailbox's organisation


@dataclass(frozen=True)
class CallbackResult:
    redirect_path: str
    session_token: str | None = None  # set when a new login session was created
    google_email: str | None = None  # the account granted (CONNECT_*)


class AuthService:
    def __init__(
        self,
        db: AsyncSession,
        google: GoogleOAuthClient,
        signer: Signer,
        sessions: SessionService,
        credentials: GoogleCredentialService,
    ) -> None:
        self._db = db
        self._google = google
        self._signer = signer
        self._sessions = sessions
        self._credentials = credentials

    # --- Starting flows ---------------------------------------------------------

    def start_login(self, next_path: str | None) -> OAuthStart:
        return self._start(OAuthPurpose.LOGIN, safe_next_path(next_path, "/dashboard"), None)

    def start_google_connect(self, user: User, next_path: str | None) -> OAuthStart:
        return self._start(
            OAuthPurpose.CONNECT_GOOGLE, safe_next_path(next_path, "/integrations"), user
        )

    def start_gmail_connect(
        self, user: User, organization_id: uuid.UUID, next_path: str | None
    ) -> OAuthStart:
        """Read-only Gmail, on top of Drive (one refresh token holds both grants)."""
        return self._start(
            OAuthPurpose.CONNECT_GMAIL,
            safe_next_path(next_path, "/integrations"),
            user,
            organization_id,
        )

    def _start(
        self,
        purpose: OAuthPurpose,
        next_path: str,
        user: User | None,
        organization_id: uuid.UUID | None = None,
    ) -> OAuthStart:
        state = new_token()
        verifier, challenge = pkce_pair()
        extra = {
            OAuthPurpose.LOGIN: (),
            OAuthPurpose.CONNECT_GOOGLE: (DRIVE_FILE_SCOPE,),
            OAuthPurpose.CONNECT_GMAIL: (DRIVE_FILE_SCOPE, GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE),
        }[purpose]
        url = self._google.authorization_url(
            state=state,
            code_challenge=challenge,
            scopes=LOGIN_SCOPES + extra,
            offline=purpose != OAuthPurpose.LOGIN,
            login_hint=user.email if user else None,
        )
        cookie = self._signer.dumps(
            {
                "s": state,
                "v": verifier,
                "p": purpose.value,
                "n": next_path,
                "u": str(user.id) if user else None,
                "o": str(organization_id) if organization_id else None,
            }
        )
        return OAuthStart(authorization_url=url, state_cookie=cookie)

    # --- Completing flows -------------------------------------------------------

    def read_state(self, cookie: str | None, state: str | None) -> FlowState:
        if not cookie or not state:
            raise OAuthError(OAuthErrorCode.STATE_MISMATCH)
        try:
            data = self._signer.loads(cookie, STATE_MAX_AGE_SECONDS)
        except InvalidSignedValue as exc:
            raise OAuthError(OAuthErrorCode.STATE_MISMATCH) from exc
        if not secrets.compare_digest(str(data.get("s", "")), state):
            raise OAuthError(OAuthErrorCode.STATE_MISMATCH)
        return FlowState(
            purpose=OAuthPurpose(data["p"]),
            next_path=data["n"],
            verifier=data["v"],
            user_id=uuid.UUID(data["u"]) if data.get("u") else None,
            organization_id=uuid.UUID(data["o"]) if data.get("o") else None,
        )

    async def complete(
        self,
        flow: FlowState,
        *,
        code: str | None,
        error: str | None,
        session_user: User | None,
        user_agent: str | None,
    ) -> CallbackResult:
        if error or not code:
            raise OAuthError(
                OAuthErrorCode.ACCESS_DENIED
                if error == "access_denied"
                else OAuthErrorCode.OAUTH_FAILED
            )
        try:
            tokens = await self._google.exchange_code(code, flow.verifier)
            if not tokens.id_token:
                raise OAuthError(OAuthErrorCode.OAUTH_FAILED)
            identity = await self._google.verify_id_token(tokens.id_token)
        except (AuthenticationError, ExternalServiceError) as exc:
            logger.warning("oauth callback failed", extra={"reason": exc.message})
            raise OAuthError(OAuthErrorCode.OAUTH_FAILED) from exc

        if not identity.email_verified:
            raise OAuthError(OAuthErrorCode.EMAIL_UNVERIFIED)

        if flow.purpose == OAuthPurpose.LOGIN:
            user = await self._upsert_user(identity)
            joined = await OrganizationService(self._db).accept_invitations(user)
            if joined:
                logger.info("invitations accepted", extra={"count": joined})
            token = await self._sessions.create(user, user_agent)
            logger.info("user signed in", extra={"user_id": str(user.id)})
            return CallbackResult(redirect_path=flow.next_path, session_token=token)

        # CONNECT_*: must be the same signed-in user who started the flow,
        # granting access with the same Google account they sign in with.
        if session_user is None or session_user.id != flow.user_id:
            raise OAuthError(OAuthErrorCode.SESSION_REQUIRED)
        if identity.sub != session_user.google_sub:
            raise OAuthError(OAuthErrorCode.WRONG_ACCOUNT)
        required = {DRIVE_FILE_SCOPE}
        if flow.purpose == OAuthPurpose.CONNECT_GMAIL:
            required |= {GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE}
        if not required <= tokens.scopes:
            raise OAuthError(OAuthErrorCode.SCOPE_DENIED)
        if not tokens.refresh_token:
            raise OAuthError(OAuthErrorCode.NO_REFRESH_TOKEN)

        await self._credentials.store(
            session_user, identity.email, tokens.refresh_token, tokens.scopes
        )
        logger.info(
            "google access granted",
            extra={"user_id": str(session_user.id), "purpose": flow.purpose.value},
        )
        return CallbackResult(redirect_path=flow.next_path, google_email=identity.email)

    async def _upsert_user(self, identity: GoogleIdentity) -> User:
        user = await self._db.scalar(select(User).where(User.google_sub == identity.sub))
        now = utc_now()
        if user is None:
            user = User(google_sub=identity.sub, email=identity.email)
            self._db.add(user)
        user.email = identity.email
        user.name = identity.name
        user.picture_url = identity.picture
        user.last_login_at = now
        await self._db.flush()
        return user
