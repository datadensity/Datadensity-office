"""Keeps the readable customer and vendor names on invoices and expenses
current (D-045): fills them in on old rows and follows renames.

The ids are what the app uses; the names are there for people reading the
sheet. A row someone else is changing at the same moment is skipped and
picked up by the next pass.
"""

import logging

from app.core.errors import ConflictError
from app.finance.drive_layout import Books
from app.services.finance.context import FinanceContext

logger = logging.getLogger(__name__)


async def refresh_party_names(ctx: FinanceContext, books: Books) -> int:
    customers = {c.id: c.name for c in books.customers}
    vendors = {v.id: v.name for v in books.vendors}
    changed = 0
    for i, invoice in enumerate(books.invoices):
        name = customers.get(invoice.customer_id)
        if name and invoice.customer_name != name:
            try:
                books.invoices[i] = await ctx.invoices.update(
                    invoice.model_copy(update={"customer_name": name}),
                    expected_version=invoice.version,
                )
                changed += 1
            except ConflictError:
                continue
    for i, expense in enumerate(books.expenses):
        if expense.vendor_id and expense.vendor_id not in vendors:
            continue  # the vendor row is missing: keep the name we have
        name = vendors.get(expense.vendor_id) if expense.vendor_id else None
        if expense.vendor_name != name:
            try:
                books.expenses[i] = await ctx.expenses.update(
                    expense.model_copy(update={"vendor_name": name}),
                    expected_version=expense.version,
                )
                changed += 1
            except ConflictError:
                continue
    if changed:
        logger.info("party names refreshed", extra={"records": changed})
    return changed
