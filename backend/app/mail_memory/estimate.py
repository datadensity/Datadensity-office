"""An invoice's kind, number and total from its text, by rules (D-058).

New documents are read by the AI. Reading years of past ones that way would cost
money for each, so past mail gets this instead: free, right for invoices with a
printed total, and silent when unsure (no labelled total means no amount)."""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.documents.extraction import DocumentType

_INVOICE = re.compile(r"\b(invoice|bill (?:no|number|date|to)|billed to)\b", re.I)
_RECEIPT = re.compile(r"\breceipt\b", re.I)
_CREDIT = re.compile(r"\bcredit note\b", re.I)
_NOT_YET = re.compile(r"\b(quotation|quote|pro[- ]?forma|purchase order|estimate)\b", re.I)

_SYMBOLS = {"₹": "INR", "$": "USD", "€": "EUR", "£": "GBP", "rs": "INR"}
_CURRENCY = r"₹|\$|€|£|rs\.?|inr|usd|eur|gbp|aed|sgd"
# An amount: with a currency, thousands separators or decimals, so that a year, a
# quantity or a phone number after a label isn't taken for money.
_AMOUNT = re.compile(
    rf"(?P<cur>{_CURRENCY})?\s*(?P<num>\d{{1,3}}(?:,\d{{2,3}})+(?:\.\d{{1,2}})?|\d+(?:\.\d{{2}})?)"
    r"(?![\d%/\-])",
    re.I,
)
_STRONG = re.compile(
    r"\b(grand total|total amount(?: payable| due)?|amount (?:payable|due)|net (?:payable|amount)"
    r"|invoice (?:total|amount|value)|balance due|total (?:due|payable|paid)|order total"
    r"|amount paid)\b",
    re.I,
)
_WEAK = re.compile(r"(?<!sub)(?<!sub )(?<!sub-)\btotal\b", re.I)
_NUMBER = re.compile(
    r"\b(?:invoice|bill|receipt|credit note)\s*(?:no|number|num|id|#)?\s*\.?\s*[:#\-]?\s*"
    r"(?P<n>(?=[A-Z0-9/\-]*\d)[A-Z0-9][A-Z0-9/\-]{2,30})\b",
    re.I,
)
_AFTER_LABEL = 60  # characters in which a label's amount must start


@dataclass(frozen=True)
class Estimate:
    kind: str
    amount: Decimal | None
    currency: str
    number: str


def _amounts(text: str, label: re.Pattern[str]) -> list[tuple[Decimal, str]]:
    found = []
    for m in label.finditer(text):
        after = text[m.end() : m.end() + _AFTER_LABEL + 20]
        for a in _AMOUNT.finditer(after):
            if a.start() > _AFTER_LABEL:
                break
            if not a["cur"] and "," not in a["num"] and "." not in a["num"]:
                continue
            try:
                value = Decimal(a["num"].replace(",", ""))
            except InvalidOperation:  # pragma: no cover - the pattern only allows numbers
                continue
            found.append((value, _code(a["cur"] or "")))
            break
    return found


def _code(symbol: str) -> str:
    symbol = symbol.lower().rstrip(".")
    return _SYMBOLS.get(symbol, symbol.upper())


def _only_currency(text: str) -> str:
    codes = {_code(m) for m in re.findall(rf"(?:{_CURRENCY})(?=\s?\d)", text, re.I)}
    return codes.pop() if len(codes) == 1 else ""


def estimate(text: str, *, sent: bool, base_currency: str) -> Estimate | None:
    """None when the text isn't an invoice, receipt or credit note."""
    if _CREDIT.search(text):
        kind = DocumentType.CREDIT_NOTE
    elif _INVOICE.search(text):
        if _NOT_YET.search(text) and not re.search(r"\btax invoice\b", text, re.I):
            return None
        kind = DocumentType.SALES_INVOICE if sent else DocumentType.PURCHASE_INVOICE
    elif _RECEIPT.search(text):
        kind = DocumentType.EXPENSE_RECEIPT
    else:
        return None
    # The largest labelled total: before-tax and part totals are smaller.
    found = _amounts(text, _STRONG) or _amounts(text, _WEAK)
    amount, currency = max(found, default=(None, ""), key=lambda f: f[0])
    number = _NUMBER.search(text)
    return Estimate(
        kind=kind.value,
        amount=amount,
        currency=currency or _only_currency(text) or base_currency,
        number=number["n"] if number else "",
    )
