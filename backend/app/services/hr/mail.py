"""Sending HR emails from the organisation's connected Gmail (D-048, D-049)."""

import uuid
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Channel, ChannelConnection, ConnectionStatus, GoogleCredential
from app.integrations.gmail import GMAIL_SEND_SCOPE, GmailClient
from app.integrations.google_api import GoogleApi

NO_GMAIL = "Connect Gmail in Integrations so Datadensity office can send emails, then press Resend."
NO_SEND = "Reconnect Gmail in Integrations to allow sending emails, then press Resend."


class CantSend(Exception):
    """No mailbox to send from; the message says what to do."""


async def gmail_sender(
    db: AsyncSession, organization_id: uuid.UUID, api: Callable[[uuid.UUID], GoogleApi]
) -> tuple[GmailClient, str]:
    """The Gmail client of the organisation's connected mailbox, and its address."""
    connection = await db.scalar(
        select(ChannelConnection).where(
            ChannelConnection.organization_id == organization_id,
            ChannelConnection.channel == Channel.GMAIL,
        )
    )
    if (
        connection is None
        or connection.status != ConnectionStatus.ACTIVE
        or connection.connected_by_user_id is None
    ):
        raise CantSend(NO_GMAIL)
    credential = await db.get(GoogleCredential, connection.connected_by_user_id)
    if credential is None or GMAIL_SEND_SCOPE not in credential.scopes.split():
        raise CantSend(NO_SEND)
    return GmailClient(api(connection.connected_by_user_id)), connection.external_account
