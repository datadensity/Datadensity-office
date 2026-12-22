"""Reads documents with Claude (plan §5.3: OCR, classification, extraction).

One request per document. Claude reads PDFs (text and scanned pages) and
photos directly, so there is no separate OCR step; the reply is constrained to
`EXTRACTION_SCHEMA` with structured outputs, then validated again here.
Everything after reading (checks, matching, proposals) is backend code
(documents/review.py, documents/proposal.py).

decisions.md D-024.
"""

import base64
import json
import logging

import anthropic
from pydantic import ValidationError

from app.documents.extraction import EXTRACTION_SCHEMA, Extraction, ReadError
from app.documents.files import PDF
from app.integrations.claude import FALLBACK_BETA, describe_error

logger = logging.getLogger(__name__)

MAX_TOKENS = 16000

SYSTEM_PROMPT = """\
You read financial documents for a small business's bookkeeping: invoices, \
bills, receipts, payment confirmations and credit notes. They may be scans or \
photos, in any language.

Classify the document and copy out its fields exactly as printed. Do not \
calculate, correct or invent values: if a value is not on the document, leave \
it empty. Write amounts as plain numbers with a dot as decimal point and no \
currency symbols or thousands separators. Write dates as YYYY-MM-DD; when a \
date's day/month order is ambiguous, pick the reading that fits the document's \
country and add the field to uncertain_fields.

The vendor is the party that sold or billed; the customer is the party that \
bought or was billed. A document issued by the business you work for is a \
sales_invoice; one issued to it is a purchase_invoice, or an expense_receipt \
if it shows the purchase as already paid.

List in uncertain_fields every field you could not read clearly, had to infer, \
or that might be wrong. Being unsure is fine; a person checks those fields."""


def _source_block(content: bytes, mime_type: str) -> dict:
    data = base64.standard_b64encode(content).decode("ascii")
    source = {"type": "base64", "media_type": mime_type, "data": data}
    return {"type": "document" if mime_type == PDF else "image", "source": source}


class ClaudeDocumentReader:
    def __init__(self, client: anthropic.AsyncAnthropic, *, model: str, effort: str) -> None:
        self._client = client
        self._model = model
        self._effort = effort

    async def read(
        self, content: bytes, mime_type: str, *, organization_name: str, base_currency: str
    ) -> Extraction:
        instructions = (
            f"The business you work for is {organization_name!r}; its base currency is "
            f"{base_currency}. Read the attached document."
        )
        try:
            response = await self._client.beta.messages.create(
                model=self._model,
                max_tokens=MAX_TOKENS,
                betas=[FALLBACK_BETA],
                fallbacks="default",
                thinking={"type": "adaptive"},
                output_config={
                    "effort": self._effort,  # type: ignore[typeddict-item]
                    "format": {"type": "json_schema", "schema": EXTRACTION_SCHEMA},
                },
                system=SYSTEM_PROMPT,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            _source_block(content, mime_type),  # type: ignore[list-item]
                            {"type": "text", "text": instructions},
                        ],
                    }
                ],
            )
        except anthropic.BadRequestError as exc:
            raise ReadError(
                f"The AI service could not read this file: {exc.message}", retryable=False
            ) from exc
        except (anthropic.AnthropicError, TypeError) as exc:
            described = describe_error(exc)
            if described is None:
                raise
            raise ReadError(described[0], retryable=described[1]) from exc

        logger.info(
            "document read",
            extra={
                "model": response.model,
                "stop_reason": response.stop_reason,
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens,
                "request_id": response._request_id,
            },
        )
        if response.stop_reason == "refusal":
            raise ReadError("The AI declined to read this document.", retryable=False)
        if response.stop_reason == "max_tokens":
            raise ReadError("The document has too much content to read in one go.", retryable=False)
        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            data = json.loads(text)
            return Extraction.model_validate({**data, "model": response.model})
        except (ValueError, KeyError, TypeError, ValidationError) as exc:
            raise ReadError("The AI returned an unexpected result.", retryable=True) from exc
