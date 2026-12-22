"""Writing and reading line sets (decisions.md D-018).

Order of a write, all under the organisation's write lock:
1. append the new lines (one request: all or none) under a fresh line_set_id;
2. write the header pointing at that set: this is the commit point;
3. delete the previous set's rows (best effort: they are invisible already).
If step 2 fails for certain (e.g. a version conflict), the new lines are removed
again. If its outcome is unknown (a timeout: Google may have applied it), they
are kept, because the header may point at them. Lines left over by a crash are
never shown, because no header points at their set.
"""

import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import Any
from uuid import UUID, uuid4

from app.finance.money import Totals, calculate
from app.integrations.google_api import GoogleTransientError
from app.models.lines import LineItem
from app.services.finance.inputs import LineIn
from app.storage.base import Repository

logger = logging.getLogger(__name__)


class LineSets[L: LineItem]:
    def __init__(
        self, organization_id: UUID, repo: Repository[L], model: type[L], parent_field: str
    ) -> None:
        self._org = organization_id
        self._repo = repo
        self._model = model
        self._parent = parent_field  # "invoice_id" | "expense_id"

    def build(
        self, parent_id: UUID, inputs: Sequence[LineIn], currency: str
    ) -> tuple[UUID, list[L], Totals]:
        """Compute every amount and the rows to write. Raises on invalid lines."""
        amounts, totals = calculate([i.to_line() for i in inputs], currency)
        line_set_id = uuid4()
        items = [
            self._model(
                organization_id=self._org,
                line_set_id=line_set_id,
                position=position,
                description=line.description,
                quantity=line.quantity,
                unit_price=line.unit_price,
                tax_rate=line.tax_rate,
                line_subtotal=amount.subtotal,
                line_tax=amount.tax,
                line_total=amount.total,
                **{self._parent: parent_id},
            )
            for position, (line, amount) in enumerate(zip(inputs, amounts, strict=True), start=1)
        ]
        return line_set_id, items, totals

    async def commit[H](self, items: Sequence[L], write_header: Callable[[], Awaitable[H]]) -> H:
        await self._repo.create_many(items)
        try:
            return await write_header()
        except GoogleTransientError:
            raise  # outcome unknown: the header may already point at these lines
        except Exception:  # definitely not written (cancelled: lines just stay hidden)
            await self._delete_quietly([i.id for i in items], "rolling back new lines")
            raise

    async def read(self, parent_id: UUID, line_set_id: UUID) -> list[L]:
        lines = [
            item
            for item in await self._repo.list(self._org)
            if self._parent_of(item) == parent_id and item.line_set_id == line_set_id
        ]
        return sorted(lines, key=lambda i: i.position)

    async def prune(self, parent_id: UUID, keep: UUID) -> None:
        """Remove superseded line sets of one document (best effort)."""
        try:
            stale = [
                item.id
                for item in await self._repo.list(self._org)
                if self._parent_of(item) == parent_id and item.line_set_id != keep
            ]
        except Exception:
            logger.warning("could not look up superseded lines", exc_info=True)
            return
        await self._delete_quietly(stale, "pruning superseded lines")

    def _parent_of(self, item: L) -> Any:
        return getattr(item, self._parent)

    async def _delete_quietly(self, ids: list[UUID], why: str) -> None:
        if not ids:
            return
        try:
            await self._repo.delete_many(self._org, ids)
        except Exception:
            logger.warning(why + " failed; they stay hidden", exc_info=True)
