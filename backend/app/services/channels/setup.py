"""Connecting and disconnecting channels, and members linking their own
addresses (Settings → Channels). Owners and admins manage connections."""

import logging
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.channels.rules import valid_whatsapp_number, whatsapp_number
from app.core.config import Settings
from app.core.errors import ConflictError, DomainValidationError, PermissionDeniedError
from app.core.security import InvalidSignedValue, Signer, TokenCipher
from app.db.models import Channel, ChannelConnection, ChannelIdentity, User
from app.integrations import slack as slack_api
from app.integrations.google_api import GoogleAccessTokens
from app.jobs.queue import JobQueue
from app.services.channels.connections import ChannelDirectory
from app.services.channels.gateway import ChannelFailure, ChannelGateway, channel_errors
from app.services.channels.gmail_sync import queue_sync
from app.services.mail_memory.imports import EMAIL, SLACK, ImportStates
from app.services.organization_service import MANAGERS, OrganizationService

logger = logging.getLogger(__name__)

SLACK_STATE_MAX_AGE = 600
TEMPLATE_NAME_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789_")


@dataclass(frozen=True)
class Availability:
    gmail: bool
    slack: bool
    whatsapp: bool


@dataclass(frozen=True)
class ConnectionView:
    channel: Channel
    status: str
    account: str
    display_name: str
    connected_by: str | None
    connected_by_me: bool  # Integrations asks before someone replaces another's mailbox
    connected_at: datetime
    last_sync_at: datetime | None
    last_error: str | None
    settings: dict[str, str]  # only what is safe to show


@dataclass(frozen=True)
class ChannelsOverview:
    available: Availability
    connections: list[ConnectionView]
    mine: list[ChannelIdentity]
    can_manage: bool
    webhooks: dict[str, str] = field(default_factory=dict)


class GmailConnectedByOther(ConflictError):
    code = "gmail_connected_by_other"


@dataclass(frozen=True)
class SlackStart:
    url: str


SAFE_SETTINGS = {
    Channel.GMAIL: (),
    Channel.SLACK: ("team_name",),
    Channel.WHATSAPP: ("display_number", "verified_name", "template_name", "template_language"),
}


class ChannelSetup:
    def __init__(
        self,
        db: AsyncSession,
        cipher: TokenCipher,
        gateway: ChannelGateway,
        queue: JobQueue,
        settings: Settings,
        tokens: GoogleAccessTokens,
        imports: ImportStates | None = None,
    ) -> None:
        self._imports = imports  # None when the company memory is turned off
        self._d = ChannelDirectory(db, cipher)
        self._orgs = OrganizationService(db)
        self._gateway = gateway
        self._queue = queue
        self._settings = settings
        self._tokens = tokens
        assert settings.secret_key is not None
        self._signer = Signer(settings.secret_key, salt="slack-install")

    # --- Overview ---------------------------------------------------------------------

    async def overview(self, user: User, org_id: uuid.UUID) -> ChannelsOverview:
        membership = await self._orgs.get_membership(user, org_id)
        views = []
        for c in await self._d.connections(org_id):
            by = await self._d.user(c.connected_by_user_id) if c.connected_by_user_id else None
            stored = ChannelDirectory.settings(c)
            views.append(
                ConnectionView(
                    channel=Channel(c.channel),
                    status=c.status,
                    account=c.external_account,
                    display_name=c.display_name,
                    connected_by=by.email if by else None,
                    connected_by_me=c.connected_by_user_id == user.id,
                    connected_at=c.created_at,
                    last_sync_at=c.last_sync_at,
                    last_error=c.last_error,
                    settings={
                        k: str(stored[k])
                        for k in SAFE_SETTINGS[Channel(c.channel)]
                        if stored.get(k)
                    },
                )
            )
        s = self._settings
        base = f"{s.public_api_url.rstrip('/')}{s.api_prefix}"
        return ChannelsOverview(
            available=Availability(
                gmail=s.gmail_enabled, slack=s.slack_enabled, whatsapp=s.whatsapp_enabled
            ),
            connections=sorted(views, key=lambda v: v.channel.value),
            mine=await self._d.identities_of(org_id, user.id),
            can_manage=membership.role in MANAGERS,
            webhooks={
                "slack_events": f"{base}/webhooks/slack/events",
                "slack_interactions": f"{base}/webhooks/slack/interactions",
                "slack_redirect": s.slack_redirect_uri,
                "whatsapp": f"{base}/webhooks/whatsapp",
            },
        )

    async def _manager(self, user: User, org_id: uuid.UUID) -> None:
        await self._orgs.get_membership(user, org_id, roles=MANAGERS)

    # --- Gmail ------------------------------------------------------------------------

    async def check_gmail_replace(self, user: User, org_id: uuid.UUID, *, replace: bool) -> None:
        """One mailbox per organisation (D-055): it is read for everyone and HR emails
        go out from it. Connecting over a mailbox someone else connected replaces it,
        so it needs an explicit `replace`; reconnecting one's own never does."""
        await self._manager(user, org_id)
        current = await self._d.connection(org_id, Channel.GMAIL)
        if (
            current is not None
            and current.connected_by_user_id not in (None, user.id)
            and not replace
        ):
            raise GmailConnectedByOther(
                f"{current.external_account} is connected. Replacing it means your mailbox "
                "is read instead, and HR emails go out from your address."
            )

    async def connect_gmail(self, user: User, org_id: uuid.UUID, google_email: str) -> None:
        """After the Google grant: this user's mailbox feeds the organisation."""
        await self._manager(user, org_id)
        self._tokens.invalidate(user.id)  # the cached access token predates the Gmail scope
        await self._d.save(
            org_id,
            Channel.GMAIL,
            external_account=google_email.lower(),
            display_name=google_email.lower(),
            user_id=user.id,
            secret=None,
            settings={},
        )
        await self._d.db.commit()
        await queue_sync(self._queue, org_id)
        if self._imports is not None:  # past mail, into the memory only (D-058)
            await self._imports.start(org_id, EMAIL, google_email.lower())

    async def sync_gmail(self, user: User, org_id: uuid.UUID) -> None:
        await self._manager(user, org_id)
        await self._d.require(org_id, Channel.GMAIL)
        await queue_sync(self._queue, org_id)

    # --- Slack ------------------------------------------------------------------------

    async def start_slack(self, user: User, org_id: uuid.UUID, next_path: str) -> SlackStart:
        if not self._settings.slack_enabled:
            raise ConflictError("Slack is not configured on this server (see docs/setup.md).")
        await self._manager(user, org_id)
        state = self._signer.dumps(
            {"o": str(org_id), "u": str(user.id), "n": next_path, "r": secrets.token_hex(8)}
        )
        url = slack_api.authorize_url(
            self._settings.slack_client_id, self._settings.slack_redirect_uri, state
        )
        return SlackStart(url)

    def read_slack_state(self, state: str | None) -> tuple[uuid.UUID, uuid.UUID, str]:
        """(organisation, user, next path) from the signed state."""
        if not state:
            raise PermissionDeniedError("The Slack install link is invalid.")
        try:
            data = self._signer.loads(state, SLACK_STATE_MAX_AGE)
        except InvalidSignedValue:
            raise PermissionDeniedError("The Slack install link expired. Try again.") from None
        return uuid.UUID(data["o"]), uuid.UUID(data["u"]), str(data.get("n") or "/integrations")

    async def finish_slack(self, user: User, org_id: uuid.UUID, code: str) -> None:
        await self._manager(user, org_id)
        s = self._settings
        try:
            with channel_errors():
                install = await self._gateway.clients.slack.exchange_code(
                    code,
                    client_id=s.slack_client_id,
                    client_secret=s.slack_client_secret.get_secret_value(),
                    redirect_uri=s.slack_redirect_uri,
                )
        except ChannelFailure as exc:
            raise ConflictError(f"Slack didn't complete the install: {exc.message}") from exc
        await self._d.save(
            org_id,
            Channel.SLACK,
            external_account=install.team_id,
            display_name=install.team_name or install.team_id,
            user_id=user.id,
            secret=install.bot_token,
            settings={"bot_user_id": install.bot_user_id, "team_name": install.team_name},
        )
        await self._d.db.commit()
        if self._imports is not None:
            await self._imports.start(org_id, SLACK, install.team_id)
        logger.info("slack connected", extra={"organization_id": str(org_id)})

    # --- WhatsApp ---------------------------------------------------------------------

    async def connect_whatsapp(
        self,
        user: User,
        org_id: uuid.UUID,
        *,
        phone_number_id: str,
        access_token: str | None,
        template_name: str | None,
        template_language: str | None,
    ) -> ConnectionView:
        """Connect the business number (checked against Meta), or change its
        template; the token may be left out to keep the stored one."""
        if not self._settings.whatsapp_enabled:
            raise ConflictError("WhatsApp is not configured on this server (see docs/setup.md).")
        await self._manager(user, org_id)
        phone_number_id = phone_number_id.strip()
        if not phone_number_id.isdigit():
            raise DomainValidationError(
                "The phone number ID is the number Meta shows, digits only."
            )
        template = (template_name or "").strip().lower() or None
        if template and not set(template) <= TEMPLATE_NAME_CHARS:
            raise DomainValidationError(
                "Template names use lower-case letters, digits and underscores."
            )
        existing = await self._d.connection(org_id, Channel.WHATSAPP)
        token = (access_token or "").strip()
        if not token:
            if existing is None or existing.external_account != phone_number_id:
                raise DomainValidationError("Enter the access token.")
            token = self._d.secret(existing)
        try:
            with channel_errors():
                number = await self._gateway.clients.whatsapp.phone_number(token, phone_number_id)
        except ChannelFailure as exc:
            raise DomainValidationError(f"Meta rejected these details: {exc.message}") from exc
        conn = await self._d.save(
            org_id,
            Channel.WHATSAPP,
            external_account=phone_number_id,
            display_name=number.verified_name or number.display_number or phone_number_id,
            user_id=user.id,
            secret=token,
            settings={
                "display_number": number.display_number,
                "verified_name": number.verified_name,
                "template_name": template or "",
                "template_language": (template_language or "en").strip() or "en",
            },
        )
        return await self._view(user, org_id, conn)

    async def _view(self, user: User, org_id: uuid.UUID, conn: ChannelConnection) -> ConnectionView:
        overview = await self.overview(user, org_id)
        return next(v for v in overview.connections if v.channel == conn.channel)

    # --- Disconnecting ----------------------------------------------------------------

    async def disconnect(self, user: User, org_id: uuid.UUID, channel: Channel) -> None:
        await self._manager(user, org_id)
        conn = await self._d.require(org_id, channel)
        if channel == Channel.SLACK and conn.encrypted_secret:
            try:
                with channel_errors():
                    await self._gateway.clients.slack.revoke(self._d.secret(conn))
            except ChannelFailure:
                logger.warning("slack token revoke failed; removing anyway")
        # Gmail keeps the Google grant (it also serves Drive); WhatsApp tokens are
        # system-user tokens managed in Meta's Business Manager.
        await self._d.remove(conn)

    # --- My addresses -----------------------------------------------------------------

    async def link_whatsapp(self, user: User, org_id: uuid.UUID, number: str) -> ChannelIdentity:
        await self._orgs.get_membership(user, org_id)
        if not valid_whatsapp_number(number):
            raise DomainValidationError(
                "Enter the number with its country code, e.g. +91 98765 43210."
            )
        return await self._d.link(org_id, user.id, Channel.WHATSAPP, whatsapp_number(number))

    async def unlink(self, user: User, org_id: uuid.UUID, channel: Channel) -> None:
        await self._orgs.get_membership(user, org_id)
        await self._d.unlink(org_id, user.id, channel)
