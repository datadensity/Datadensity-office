"""What the webhook endpoints do once a request is authentic: find the
organisation, queue the work, and answer fast (Slack wants a reply within
3 seconds; Meta retries slow webhooks)."""

import logging
from typing import Any

from sqlalchemy import select

from app.channels import payloads
from app.channels.notices import slack_reject_view
from app.db.models import Channel, ChannelNotification, DeliveryStatus
from app.jobs.queue import JobQueue
from app.models.messages import Source
from app.services.channels.approvals import queue_decision
from app.services.channels.connections import ChannelDirectory
from app.services.channels.gateway import ChannelFailure, ChannelGateway, channel_errors
from app.services.channels.pipeline import enqueue_message
from app.services.mail_memory.chats import queue_whatsapp
from app.services.mail_memory.slack import queue_slack, said_by_someone

logger = logging.getLogger(__name__)


class Webhooks:
    def __init__(self, gateway: ChannelGateway, queue: JobQueue, *, memory: bool = False) -> None:
        self._gateway = gateway
        self._queue = queue
        self._memory = memory  # also keep what is said for the company memory (D-058)

    # --- Slack ------------------------------------------------------------------------

    async def slack_event(self, body: dict[str, Any]) -> None:
        team_id = str(body.get("team_id", ""))
        async with self._gateway.directory() as d:
            conn = await d.by_account(Channel.SLACK, team_id)
            if conn is None:
                logger.info("slack event for an unknown workspace")
                return
            bot_user_id = str(ChannelDirectory.settings(conn).get("bot_user_id", ""))
            org_id = conn.organization_id
        event = body.get("event") or {}
        # Everything said in the app's channels is kept; only what is said to the app
        # goes on to the Inbox and gets an answer.
        kinds = ("message", "app_mention")
        if self._memory and event.get("type") in kinds and said_by_someone(event, bot_user_id):
            await queue_slack(self._queue, org_id, team_id, event)
        incoming = payloads.slack_message(team_id, event, bot_user_id)
        if incoming is not None:
            await enqueue_message(self._queue, org_id, incoming)

    async def slack_interaction(self, payload: dict[str, Any]) -> None:
        action = payloads.slack_interaction(payload)
        if action is None:
            return
        async with self._gateway.directory() as d:
            conn = await d.by_account(Channel.SLACK, action.team_id)
            if conn is None:
                return
            org_id = conn.organization_id
            token = d.secret(conn)
        if isinstance(action, payloads.SlackRejectDialog):
            # Must open within 3 seconds of the click: done here, not in a job.
            try:
                with channel_errors():
                    await self._gateway.clients.slack.open_view(
                        token,
                        action.trigger_id,
                        slack_reject_view(action.private_metadata, action.summary),
                    )
            except ChannelFailure as exc:
                logger.warning("slack dialog failed", extra={"error": exc.message})
            return
        await queue_decision(
            self._queue,
            org_id,
            source=Source.SLACK,
            sender=action.user_id,
            request_id=action.request_id,
            decision=action.decision,
            reason=action.reason,
            reply_to=action.reply_to,
            dedupe=action.dedupe,
        )

    # --- WhatsApp ---------------------------------------------------------------------

    async def whatsapp(self, body: dict[str, Any]) -> None:
        for entry in body.get("entry") or []:
            for change in entry.get("changes") or []:
                await self._whatsapp_change(change.get("value") or {})

    async def _whatsapp_change(self, value: dict[str, Any]) -> None:
        phone_number_id = str((value.get("metadata") or {}).get("phone_number_id", ""))
        async with self._gateway.directory() as d:
            conn = await d.by_account(Channel.WHATSAPP, phone_number_id)
            if conn is None:
                logger.info("whatsapp event for an unknown number")
                return
            org_id = conn.organization_id
            await self._statuses(d, value.get("statuses") or [])
        names = {
            str(c.get("wa_id", "")): str((c.get("profile") or {}).get("name", ""))
            for c in value.get("contacts") or []
        }
        for m in value.get("messages") or []:
            decided = payloads.whatsapp_decision(m)
            if decided is not None:
                decision, request_id = decided
                await queue_decision(
                    self._queue,
                    org_id,
                    source=Source.WHATSAPP,
                    sender=str(m.get("from", "")),
                    request_id=request_id,
                    decision=decision,
                    reply_to={"to": str(m.get("from", "")), "message_id": str(m.get("id", ""))},
                    dedupe=f"whatsapp:{m.get('id')}",
                )
                continue
            incoming = payloads.whatsapp_message(m, names)
            if incoming is not None:
                if self._memory:
                    await queue_whatsapp(self._queue, org_id, incoming)
                await enqueue_message(self._queue, org_id, incoming)

    async def _statuses(self, d: ChannelDirectory, statuses: list[dict[str, Any]]) -> None:
        for st in statuses:
            status = payloads.WHATSAPP_STATUSES.get(str(st.get("status", "")))
            if status is None:
                continue
            rows = await d.db.scalars(
                select(ChannelNotification).where(
                    ChannelNotification.channel == Channel.WHATSAPP,
                    ChannelNotification.external_id == str(st.get("id", "")),
                )
            )
            for row in rows:
                # Receipts can arrive out of order: never step back from READ.
                if row.status == DeliveryStatus.READ and status != "FAILED":
                    continue
                row.status = status
                if status == "FAILED":
                    errors = st.get("errors") or [{}]
                    row.error = str(errors[0].get("title") or errors[0].get("message") or "")[:500]
        await d.db.flush()
