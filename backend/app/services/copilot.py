"""The AI finance copilot (plan §6; decisions.md D-026).

A fixed workflow, not an agent loop:

    message ─► model.understand ─► Understanding (JSON, validated)
        command  ─► copilot/drafts.py  ─► Draft     (nothing written)
        question ─► copilot/queries.py ─► QueryResult ─► model.answer ─► reply
        about email ─► mail memory search (D-056) ─► QueryResult ─► model.answer ─► reply

The model never touches records. A draft is written only when a person
confirms it, through the normal finance API, with its validation, permissions,
approval workflow and audit log.
"""

import contextlib
import logging
from dataclasses import dataclass

from app.copilot.drafts import (
    Draft,
    DraftKind,
    contact_draft,
    expense_draft,
    find_invoice,
    invoice_draft,
    invoice_update_draft,
    payment_draft,
)
from app.copilot.mail import excerpts, mail_query, mail_result
from app.copilot.queries import Books, QueryResult, findings, run_query
from app.copilot.understanding import (
    CopilotModel,
    CopilotUnavailable,
    Intent,
    Topic,
    Turn,
    Understanding,
)
from app.core.errors import ExternalServiceError
from app.mail_memory.query import MailSearcher
from app.models.banking import BankAccount
from app.services.finance.banking import readable_transactions
from app.services.finance.context import FinanceContext
from app.services.finance.invoices import DEFAULT_PAYMENT_TERMS_DAYS, InvoiceService

logger = logging.getLogger(__name__)

HELP = (
    "I can draft invoices, expenses, customers and vendors, record a payment a customer "
    "made, change a draft invoice's due date or notes, find records, answer questions "
    "about what is owed, overdue, spent, invoiced or in the bank, and find anything in your "
    "emails, chats and documents. "
    "What would you like to do?"
)
MAIL_MANAGERS_ONLY = "Only owners and admins can search the company's emails, chats and documents."
MAIL_NOT_HERE = (
    "Everyone in this channel would see the answer. Ask me in a direct message, or in "
    "Datadensity office."
)
MAIL_OFF = "Mail search is turned off on this server (MAIL_MEMORY_ENABLED=false)."


class CopilotUnavailableError(ExternalServiceError):
    status_code = 503
    code = "copilot_unavailable"


@dataclass(frozen=True)
class CopilotReply:
    intent: Intent
    reply: str
    draft: Draft | None = None
    result: QueryResult | None = None


class CopilotService:
    def __init__(
        self,
        ctx: FinanceContext,
        model: CopilotModel,
        *,
        organization_name: str,
        mail: MailSearcher | None = None,
        mail_allowed: bool = False,
        private: bool = True,
    ) -> None:
        self._ctx = ctx
        self._model = model
        self._organization_name = organization_name
        self._mail = mail
        self._mail_allowed = mail_allowed  # owners and admins: the mailbox is the company's
        self._private = private  # only the person who asks reads the answer

    def _context(self) -> str:
        today = self._ctx.today()
        return (
            f"Today is {today:%A} {today.isoformat()} (time zone {self._ctx.timezone}). "
            f"The business is {self._organization_name!r}; its base currency is "
            f"{self._ctx.base_currency}."
        )

    async def ask(self, message: str, history: list[Turn]) -> CopilotReply:
        """Raises CopilotUnavailableError when the instruction can't be read at all."""
        context = self._context()
        try:
            u = await self._model.understand(message, history, context=context)
        except CopilotUnavailable as exc:
            raise CopilotUnavailableError(str(exc)) from exc
        if u.intent == Intent.UNCLEAR:
            reply = CopilotReply(u.intent, u.missing or HELP)
        elif u.intent in (Intent.QUESTION, Intent.FIND_RECORDS):
            reply = await self._query(message, u, context)
        else:
            reply = await self._draft(u)
        logger.info(
            "copilot reply",
            extra={
                "intent": u.intent.value,
                "topic": u.topic.value,
                "draft": reply.draft.kind.value if reply.draft else None,
                "draft_ready": reply.draft.ready if reply.draft else None,
                "rows": reply.result.count if reply.result else None,
            },
        )
        return reply

    # --- Commands -------------------------------------------------------------------

    async def _draft(self, u: Understanding) -> CopilotReply:
        org = self._ctx.organization_id
        today = self._ctx.today()
        base = self._ctx.base_currency
        match u.intent:
            case Intent.CREATE_INVOICE:
                draft = invoice_draft(
                    u,
                    await self._ctx.customers.list(org),
                    today=today,
                    base_currency=base,
                    default_terms_days=DEFAULT_PAYMENT_TERMS_DAYS,
                )
            case Intent.RECORD_EXPENSE:
                draft = expense_draft(
                    u,
                    await self._ctx.vendors.list(org),
                    today=today,
                    base_currency=base,
                    accounts=await self._accounts(),
                )
            case Intent.RECORD_PAYMENT:
                draft = payment_draft(
                    u,
                    await self._ctx.invoices.list(org),
                    await self._ctx.customers.list(org),
                    await self._accounts(),
                    today=today,
                )
            case Intent.CREATE_CUSTOMER:
                draft = contact_draft(u, "customers", await self._ctx.customers.list(org))
            case Intent.CREATE_VENDOR:
                draft = contact_draft(u, "vendors", await self._ctx.vendors.list(org))
            case _:  # UPDATE_INVOICE
                invoice = find_invoice(u.invoice_number, await self._ctx.invoices.list(org))
                lines = (await InvoiceService(self._ctx).get(invoice.id)).lines if invoice else []
                draft = invoice_update_draft(u, invoice, lines or [])
        return CopilotReply(u.intent, _draft_reply(draft), draft=draft)

    async def _accounts(self) -> list[BankAccount]:
        """Bank and cash accounts; none while the spreadsheet predates them (D-047)."""
        try:
            return await self._ctx.bank_accounts.list(self._ctx.organization_id)
        except Exception:
            logger.warning("bank accounts unreadable", exc_info=True)
            return []

    # --- Questions ------------------------------------------------------------------

    async def _query(self, message: str, u: Understanding, context: str) -> CopilotReply:
        if u.topic == Topic.NONE:
            return CopilotReply(u.intent, u.missing or HELP)
        if u.topic == Topic.MAIL:
            return await self._mail_query(message, u, context)
        org = self._ctx.organization_id
        books = Books(
            customers=await self._ctx.customers.list(org),
            vendors=await self._ctx.vendors.list(org),
            invoices=await self._ctx.invoices.list(org),
            expenses=await self._ctx.expenses.list(org),
            accounts=await self._accounts(),
            transactions=await readable_transactions(self._ctx) or [],
        )
        result = run_query(u, books, self._ctx.today())
        if result is None:  # pragma: no cover - every topic but NONE has a runner
            return CopilotReply(u.intent, HELP)
        reply = _plain_summary(result)
        # Phrase an answer only for questions with something to say; an empty
        # result or a plain lookup gets the summary.
        if u.intent == Intent.QUESTION and result.count:
            # If phrasing fails, the figures and table are still right: keep the summary.
            with contextlib.suppress(CopilotUnavailable):
                reply = await self._model.answer(message, findings(result), context=context)
        return CopilotReply(u.intent, reply, result=result)

    async def _mail_query(self, message: str, u: Understanding, context: str) -> CopilotReply:
        if self._mail is None:
            return CopilotReply(u.intent, MAIL_OFF)
        if not self._mail_allowed:
            return CopilotReply(u.intent, MAIL_MANAGERS_ONLY)
        if not self._private:
            return CopilotReply(u.intent, MAIL_NOT_HERE)
        q, notes = mail_query(u, self._ctx.base_currency)
        found = await self._mail.search(self._ctx.organization_id, q)
        result = mail_result(found, q, notes)
        reply = _plain_summary(result) if result.count else " ".join(result.notes)
        if result.count:
            with contextlib.suppress(CopilotUnavailable):
                reply = await self._model.answer(
                    message, findings(result) + excerpts(found), context=context
                )
        return CopilotReply(u.intent, reply, result=result)


def _draft_reply(draft: Draft) -> str:
    if draft.problems:
        return " ".join(draft.problems)
    action = {DraftKind.INVOICE_UPDATE: "apply", DraftKind.PAYMENT: "record"}.get(
        draft.kind, "save"
    )
    return (
        f"{draft.title} is ready. Check it below and confirm to {action} it; "
        "nothing is saved until then."
    )


def _plain_summary(result: QueryResult) -> str:
    if not result.count:
        text = f"No records found for {result.title.lower()}."
    else:
        text = f"{result.title}: {result.count} record{'s' if result.count != 1 else ''}."
    totals = [f"{f.label} {f.currency} {f.amount}" for f in result.figures]
    parts = [text, "; ".join(totals) + "." if totals and result.count else "", *result.notes]
    return " ".join(p for p in parts if p)
