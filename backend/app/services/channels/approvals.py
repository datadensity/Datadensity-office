"""Approvals on Slack and WhatsApp (plan §8.2, §8.3).

- `notify_approval` job: when a request is submitted, each approver gets it
  with Approve / Reject buttons (Slack DM; WhatsApp buttons inside the
  24-hour window, or the approved template outside it). When it is decided,
  the Slack messages are updated and the submitter is told.
- `channel_decision` job: a button pressed in Slack or WhatsApp. The person is
  identified as a member and decides through ApprovalService, with exactly the
  same rules as the web app (policy, four-eyes, version pinning, audit).
"""

import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import timedelta

from sqlalchemy import select

from app.approvals.policy import Approver, may_approve
from app.approvals.workflow import OPEN
from app.channels import notices
from app.core.errors import AppError
from app.db.base import utc_now
from app.db.models import (
    Channel,
    ChannelConnection,
    ChannelIdentity,
    ChannelNotification,
    DeliveryStatus,
    Organization,
    Role,
)
from app.jobs.queue import ClaimedJob, JobQueue
from app.jobs.worker import JobError
from app.models.approvals import ApprovalRequest, ApprovalStatus
from app.models.messages import Source
from app.services.approvals.service import ApprovalService
from app.services.channels.connections import ChannelDirectory, Member
from app.services.channels.events import ApprovalEvent
from app.services.channels.gateway import ChannelFailure, ChannelGateway, channel_errors
from app.services.documents.processor import OrganizationHandle
from app.services.organization_service import approval_policy

logger = logging.getLogger(__name__)

CHANNEL_DECISION = "channel_decision"
NOTIFIER_ACTOR = "system:channels"
WHATSAPP_WINDOW = timedelta(hours=24)

OpenAs = Callable[[uuid.UUID, str], AbstractAsyncContextManager[OrganizationHandle]]


async def queue_decision(
    queue: JobQueue,
    organization_id: uuid.UUID,
    *,
    source: Source,
    sender: str,
    request_id: uuid.UUID,
    decision: str,
    reason: str = "",
    reply_to: dict[str, str],
    dedupe: str,
) -> None:
    await queue.enqueue(
        CHANNEL_DECISION,
        {
            "source": source.value,
            "sender": sender,
            "request_id": str(request_id),
            "decision": decision,
            "reason": reason,
            "reply_to": reply_to,
        },
        organization_id=organization_id,
        dedupe_key=f"{CHANNEL_DECISION}:{dedupe}",
        max_attempts=3,
    )


def _in_window(identity: ChannelIdentity) -> bool:
    seen = identity.last_inbound_at
    if seen is None:
        return False
    if seen.tzinfo is None:  # SQLite hands back naive UTC
        seen = seen.replace(tzinfo=utc_now().tzinfo)
    return utc_now() - seen < WHATSAPP_WINDOW


class ApprovalNotifier:
    """The `notify_approval` job handler."""

    def __init__(self, open_organization: OpenAs, gateway: ChannelGateway, frontend_url: str):
        self._open = open_organization
        self._gateway = gateway
        self._frontend = frontend_url

    async def __call__(self, job: ClaimedJob) -> None:
        if job.organization_id is None:
            raise JobError("Job has no organisation", retryable=False)
        org_id = job.organization_id
        async with self._open(org_id, NOTIFIER_ACTOR) as org:
            request = await org.ctx.approvals.get(org_id, uuid.UUID(job.payload["request_id"]))
        async with self._gateway.directory() as d:
            connections = {
                Channel(c.channel): c
                for c in await d.connections(org_id)
                if c.channel in (Channel.SLACK, Channel.WHATSAPP)
            }
            if not connections:
                return
            if ApprovalEvent(job.payload["event"]) == ApprovalEvent.SUBMITTED:
                await self._ask(d, org_id, request, connections)
            else:
                await self._tell(d, org_id, request, connections)

    # --- Asking the approvers ---------------------------------------------------------

    async def _ask(
        self,
        d: ChannelDirectory,
        org_id: uuid.UUID,
        request: ApprovalRequest,
        connections: dict[Channel, ChannelConnection],
    ) -> None:
        if request.status not in OPEN:
            return
        org = await d.db.get(Organization, org_id)
        if org is None:
            return
        policy = approval_policy(org)
        sent = await self._sent(d, request.id, "request")
        link = notices.approval_link(self._frontend, request.id)
        for member in await d.members(org_id):
            if not may_approve(Role(member.role), policy):
                continue
            if member.actor == request.proposed_by and not policy.self_approval:
                continue
            for channel, conn in connections.items():
                if (channel, member.user_id) in sent:
                    continue
                await self._send(d, conn, member, request, link, kind="request")

    # --- After the decision -----------------------------------------------------------

    async def _tell(
        self,
        d: ChannelDirectory,
        org_id: uuid.UUID,
        request: ApprovalRequest,
        connections: dict[Channel, ChannelConnection],
    ) -> None:
        if request.status in OPEN:
            return
        link = notices.approval_link(self._frontend, request.id)
        slack = connections.get(Channel.SLACK)
        if slack is not None:
            rows = await d.db.scalars(
                select(ChannelNotification).where(
                    ChannelNotification.approval_id == request.id,
                    ChannelNotification.channel == Channel.SLACK,
                    ChannelNotification.kind == "request",
                    ChannelNotification.status != DeliveryStatus.FAILED,
                )
            )
            token = d.secret(slack)
            for row in rows:
                try:
                    with channel_errors():
                        await self._gateway.clients.slack.update(
                            token,
                            row.recipient,
                            row.external_id or "",
                            notices.outcome_text(request, link),
                            notices.slack_outcome_blocks(request, link),
                        )
                except ChannelFailure as exc:
                    logger.warning("slack update failed", extra={"error": exc.message})

        # Tell the submitter, unless they decided it themselves.
        if request.status == ApprovalStatus.SUPERSEDED or request.decided_by == request.proposed_by:
            return
        submitter = await d.member_by_email(org_id, notices.person(request.proposed_by))
        if submitter is None:
            return
        sent = await self._sent(d, request.id, "outcome")
        for channel, conn in connections.items():
            if (channel, submitter.user_id) not in sent:
                await self._send(d, conn, submitter, request, link, kind="outcome")

    # --- Sending ----------------------------------------------------------------------

    async def _sent(
        self, d: ChannelDirectory, request_id: uuid.UUID, kind: str
    ) -> set[tuple[Channel, uuid.UUID | None]]:
        rows = await d.db.scalars(
            select(ChannelNotification).where(
                ChannelNotification.approval_id == request_id, ChannelNotification.kind == kind
            )
        )
        return {(Channel(r.channel), r.user_id) for r in rows}

    async def _send(
        self,
        d: ChannelDirectory,
        conn: ChannelConnection,
        member: Member,
        request: ApprovalRequest,
        link: str,
        *,
        kind: str,
    ) -> None:
        channel = Channel(conn.channel)
        token = d.secret(conn)
        row = ChannelNotification(
            organization_id=conn.organization_id,
            channel=channel,
            approval_id=request.id,
            user_id=member.user_id,
            recipient="",
            kind=kind,
        )
        try:
            with channel_errors():
                if channel == Channel.SLACK:
                    sent = await self._slack(d, conn, token, member, request, link, kind)
                else:
                    sent = await self._whatsapp(d, conn, token, member, request, link, kind)
        except ChannelFailure as exc:
            if exc.revoked:
                await d.record_error(conn, exc.message)
            row.status = DeliveryStatus.FAILED
            row.error = exc.message[:500]
            sent = ("", None)
        if sent is None:
            return  # no address for this member on this channel
        row.recipient, row.external_id = sent
        d.db.add(row)
        await d.db.flush()

    async def _slack(
        self,
        d: ChannelDirectory,
        conn: ChannelConnection,
        token: str,
        member: Member,
        request: ApprovalRequest,
        link: str,
        kind: str,
    ) -> tuple[str, str | None] | None:
        slack = self._gateway.clients.slack
        identity = await d.address_of(conn.organization_id, member.user_id, Channel.SLACK)
        if identity is None:
            person = await slack.user_by_email(token, member.email)
            if person is None:
                return None
            identity = await d.link(conn.organization_id, member.user_id, Channel.SLACK, person.id)
        if kind == "request":
            text = notices.request_text(request, link)
            blocks = notices.slack_request_blocks(request, link)
        else:
            text = notices.outcome_text(request, link)
            blocks = notices.slack_outcome_blocks(request, link)
        channel_id, ts = await slack.post(token, identity.address, text, blocks=blocks)
        return channel_id, ts

    async def _whatsapp(
        self,
        d: ChannelDirectory,
        conn: ChannelConnection,
        token: str,
        member: Member,
        request: ApprovalRequest,
        link: str,
        kind: str,
    ) -> tuple[str, str | None] | None:
        wa = self._gateway.clients.whatsapp
        identity = await d.address_of(conn.organization_id, member.user_id, Channel.WHATSAPP)
        if identity is None:
            return None
        to = identity.address
        settings = ChannelDirectory.settings(conn)
        template = settings.get("template_name")
        if _in_window(identity):
            if kind == "request":
                wamid = await wa.send_buttons(
                    token,
                    conn.external_account,
                    to,
                    notices.request_text(request, link),
                    notices.whatsapp_buttons(request),
                )
            else:
                wamid = await wa.send_text(
                    token, conn.external_account, to, notices.outcome_text(request, link)
                )
        elif template and kind == "request":
            wamid = await wa.send_template(
                token,
                conn.external_account,
                to,
                name=template,
                language=settings.get("template_language") or "en",
                body_params=[request.summary, notices.person(request.proposed_by)],
                button_payloads=[bid for bid, _ in notices.whatsapp_buttons(request)],
            )
        else:
            raise ChannelFailure(
                "Outside WhatsApp's 24-hour window and no approval template is set.",
                retryable=False,
            )
        return to, wamid


class ChannelDecider:
    """The `channel_decision` job handler: Approve / Reject pressed in a chat."""

    def __init__(self, open_organization: OpenAs, gateway: ChannelGateway, queue: JobQueue):
        self._open = open_organization
        self._gateway = gateway
        self._queue = queue

    async def __call__(self, job: ClaimedJob) -> None:
        if job.organization_id is None:
            raise JobError("Job has no organisation", retryable=False)
        org_id = job.organization_id
        p = job.payload
        source = Source(p["source"])
        reply_to: dict[str, str] = p.get("reply_to") or {}
        try:
            member = await self._gateway.identify(org_id, source, p["sender"])
        except ChannelFailure as exc:
            raise JobError(exc.message, retryable=exc.retryable) from exc
        if member is None:
            await self._answer(
                org_id, source, reply_to, "Only members of the organisation can decide approvals."
            )
            return
        async with self._gateway.directory() as d:
            org = await d.db.get(Organization, org_id)
            if org is None:
                return
            policy = approval_policy(org)
        decision = p["decision"]
        async with self._open(org_id, member.actor) as handle:
            service = ApprovalService(
                handle.ctx, Approver(member.actor, Role(member.role)), policy, self._queue
            )
            try:
                request = await handle.ctx.approvals.get(org_id, uuid.UUID(p["request_id"]))
                if decision == notices.APPROVE:
                    request = await service.approve(request.id, version=request.version)
                else:
                    reason = (
                        p.get("reason") or ""
                    ).strip() or f"Rejected on {source.value.title()}."
                    request = await service.reject(
                        request.id, version=request.version, reason=reason
                    )
                text = f"{notices.outcome_line(request)} {request.summary}"
            except AppError as exc:
                text = f"Couldn't {decision} it: {exc.message}"
        logger.info("channel decision", extra={"channel": source.value, "decision": decision})
        await self._answer(org_id, source, reply_to, text)

    async def _answer(
        self, org_id: uuid.UUID, source: Source, reply_to: dict[str, str], text: str
    ) -> None:
        try:
            await self._gateway.reply(org_id, source, reply_to, text)
        except ChannelFailure as exc:
            logger.warning("decision reply failed", extra={"error": exc.message})
