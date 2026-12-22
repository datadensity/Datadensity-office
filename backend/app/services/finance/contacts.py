"""Customers and vendors (plan §4.1, §4.2): one implementation for both."""

from dataclasses import dataclass
from uuid import UUID

from pydantic import Field

from app.core.errors import ConflictError, PermissionDeniedError
from app.finance.matching import ContactKeys, MatchReason, match_reasons
from app.models.contacts import Contact, ContactStatus, Customer, Vendor
from app.services.finance.context import FinanceContext
from app.services.finance.inputs import Currency, Email, InputModel, LongText, Name, ShortText
from app.storage.base import Repository


class ContactInput(InputModel):
    name: Name
    email: Email | None = None
    phone: ShortText | None = None
    tax_id: ShortText | None = None
    currency: Currency | None = None
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    notes: LongText | None = None


class CustomerInput(ContactInput):
    billing_address: LongText | None = None


class VendorInput(ContactInput):
    address: LongText | None = None


class PossibleDuplicate(ConflictError):
    """Looks like an existing record. Callers may confirm and retry with
    `allow_duplicate` (plan §4.5 duplicate detection)."""

    code = "possible_duplicate"


@dataclass(frozen=True)
class ContactMatch[C: Contact]:
    contact: C
    reasons: list[MatchReason]


def _keys(c: Contact | ContactInput) -> ContactKeys:
    return ContactKeys(name=c.name, email=c.email, tax_id=c.tax_id)


def _matches_text(c: Contact, q: str) -> bool:
    q = q.casefold()
    return any(q in (v or "").casefold() for v in (c.name, c.email, c.tax_id, c.phone))


class ContactService[C: Contact, I: ContactInput]:
    def __init__(
        self, ctx: FinanceContext, repo: Repository[C], model: type[C], entity: str
    ) -> None:
        self._ctx = ctx
        self._repo = repo
        self._model = model
        self.entity = entity  # "customer" | "vendor", for messages

    @property
    def _org(self) -> UUID:
        return self._ctx.organization_id

    async def search(self, *, q: str | None = None, include_archived: bool = False) -> list[C]:
        contacts = await self._repo.list(self._org)
        if not include_archived:
            contacts = [c for c in contacts if c.status == ContactStatus.ACTIVE]
        if q:
            contacts = [c for c in contacts if _matches_text(c, q)]
        return sorted(contacts, key=lambda c: c.name.casefold())

    async def get(self, contact_id: UUID) -> C:
        return await self._repo.get(self._org, contact_id)

    async def require_active(self, contact_id: UUID) -> C:
        contact = await self.get(contact_id)
        if contact.status != ContactStatus.ACTIVE:
            raise ConflictError(
                f"This {self.entity} is archived. Restore it before using it.",
                details={"id": str(contact_id)},
            )
        return contact

    async def match(self, keys: ContactKeys) -> list[ContactMatch[C]]:
        """Existing contacts that look like the same business, strongest first."""
        found = [
            ContactMatch(c, reasons)
            for c in await self._repo.list(self._org)
            if (reasons := match_reasons(keys, _keys(c)))
        ]
        rank = list(MatchReason)
        return sorted(found, key=lambda m: (rank.index(m.reasons[0]), m.contact.name.casefold()))

    async def create(
        self, data: I, *, allow_duplicate: bool = False, idempotency_key: str | None = None
    ) -> C:
        async with self._ctx.lock(self._org):
            if idempotency_key and (done := await self._repo.existing(self._org, idempotency_key)):
                return done
            if not allow_duplicate:
                await self._refuse_duplicates(data)
            record = self._model(organization_id=self._org, **data.values())
            return await self._repo.create(record, idempotency_key=idempotency_key)

    async def update(
        self, contact_id: UUID, data: I, *, version: int, allow_duplicate: bool = False
    ) -> C:
        async with self._ctx.lock(self._org):
            current = await self.get(contact_id)
            if not allow_duplicate:
                await self._refuse_duplicates(data, ignore=contact_id)
            updated = current.model_copy(update=data.values())
            return await self._repo.update(updated, expected_version=version)

    async def set_archived(self, contact_id: UUID, archived: bool, *, version: int) -> C:
        if not self._ctx.is_manager:
            raise PermissionDeniedError(f"Only owners and admins can archive a {self.entity}.")
        async with self._ctx.lock(self._org):
            current = await self.get(contact_id)
            status = ContactStatus.ARCHIVED if archived else ContactStatus.ACTIVE
            return await self._repo.update(
                current.model_copy(update={"status": status}), expected_version=version
            )

    async def _refuse_duplicates(self, data: I, ignore: UUID | None = None) -> None:
        matches = [m for m in await self.match(_keys(data)) if m.contact.id != ignore]
        if matches:
            raise PossibleDuplicate(
                f"This looks like an existing {self.entity}: {matches[0].contact.name}.",
                details={
                    "matches": [
                        {
                            "id": str(m.contact.id),
                            "name": m.contact.name,
                            "status": m.contact.status,
                            "reasons": [str(r) for r in m.reasons],
                        }
                        for m in matches[:5]
                    ]
                },
            )


def customer_service(ctx: FinanceContext) -> ContactService[Customer, CustomerInput]:
    return ContactService(ctx, ctx.customers, Customer, "customer")


def vendor_service(ctx: FinanceContext) -> ContactService[Vendor, VendorInput]:
    return ContactService(ctx, ctx.vendors, Vendor, "vendor")
