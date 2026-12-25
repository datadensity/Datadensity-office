"""Xero, the first accounting provider (plan §10; decisions.md D-033).

OAuth 2.0 authorisation code flow against Xero's identity service; data calls
go to the Accounting API with the `xero-tenant-id` header. Endpoints and
fields follow Xero's published OpenAPI spec (xero_accounting.yaml,
xero-identity.yaml). Creates carry an `Idempotency-Key`, so a retried request
never makes a second invoice.

Sales invoices are `ACCREC`, Datadensity office's expenses are supplier bills
(`ACCPAY`). Lines are sent tax-exclusive with an account code and a tax type.
"""

import base64
import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode

import httpx2 as httpx

from app.accounting.adapter import (
    AccountingDocument,
    AccountingError,
    ContactData,
    DocumentKind,
    Grant,
    LedgerAccount,
    PostAs,
    PostedDocument,
    Provider,
    Session,
    TaxRate,
    Tenant,
)

logger = logging.getLogger(__name__)

AUTHORIZE_URL = "https://login.xero.com/identity/connect/authorize"
TOKEN_URL = "https://identity.xero.com/connect/token"
REVOKE_URL = "https://identity.xero.com/connect/revocation"
CONNECTIONS_URL = "https://api.xero.com/Connections"
API = "https://api.xero.com/api.xro/2.0"

# Apps created since March 2026 use Xero's granular scopes; override with
# XERO_SCOPES to match what the app's configuration in Xero lists.
DEFAULT_SCOPES = (  # the same default as Settings.xero_scopes
    "openid profile email offline_access "
    "accounting.invoices accounting.contacts accounting.settings.read"
)

_KIND = {DocumentKind.SALE: "ACCREC", DocumentKind.BILL: "ACCPAY"}
_STATUS = {PostAs.DRAFT: "DRAFT", PostAs.APPROVED: "AUTHORISED"}


def _decimal(value: Any) -> Decimal | None:
    try:
        return None if value is None else Decimal(str(value))
    except InvalidOperation:
        return None


def _amount(value: Decimal) -> float:
    # Xero takes JSON numbers; Datadensity office's amounts have at most 4 decimals.
    return float(value)


def _error_message(body: Any) -> str:
    """Xero's validation messages (Elements[].ValidationErrors[].Message), or its summary."""
    if not isinstance(body, dict):
        return ""
    messages = [
        v.get("Message", "")
        for element in body.get("Elements") or []
        for v in (element.get("ValidationErrors") or [])
    ]
    found = [m for m in messages if m]
    if found:
        return "; ".join(dict.fromkeys(found))
    return str(body.get("Message") or body.get("Detail") or body.get("error") or "")


class XeroAdapter:
    provider = Provider.XERO

    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        scopes: str = DEFAULT_SCOPES,
    ) -> None:
        self._http = http
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._scopes = scopes

    # --- Authorisation ----------------------------------------------------------------

    def authorize_url(self, state: str) -> str:
        query = {
            "response_type": "code",
            "client_id": self._client_id,
            "redirect_uri": self._redirect_uri,
            "scope": self._scopes,
            "state": state,
        }
        return f"{AUTHORIZE_URL}?{urlencode(query)}"

    async def exchange_code(self, code: str) -> Grant:
        return await self._token(
            {"grant_type": "authorization_code", "code": code, "redirect_uri": self._redirect_uri}
        )

    async def refresh(self, refresh_token: str) -> Grant:
        # Xero issues a new refresh token each time; the caller stores it.
        return await self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    async def tenants(self, access_token: str) -> list[Tenant]:
        body = await self._send("GET", CONNECTIONS_URL, access_token, tenant=None)
        return [
            Tenant(
                id=c["tenantId"],
                name=c.get("tenantName") or c["tenantId"],
                connection_id=c["id"],
                updated_at=_parse_time(c.get("updatedDateUtc")),
            )
            for c in body or []
            if c.get("tenantType", "ORGANISATION") == "ORGANISATION"
        ]

    async def disconnect(self, access_token: str, refresh_token: str, tenant: Tenant) -> None:
        """Remove this tenant's connection, then revoke the grant. Best effort:
        Datadensity office forgets the tokens either way."""
        try:
            await self._send(
                "DELETE", f"{CONNECTIONS_URL}/{tenant.connection_id}", access_token, tenant=None
            )
        except AccountingError as exc:
            logger.info("xero connection removal failed", extra={"reason": exc.message})
        try:
            await self._http.post(
                REVOKE_URL, data={"token": refresh_token}, headers=self._basic_auth()
            )
        except httpx.HTTPError:
            logger.info("xero token revocation failed", exc_info=True)

    # --- Reference data ---------------------------------------------------------------

    async def accounts(self, session: Session) -> list[LedgerAccount]:
        body = await self._api("GET", "/Accounts", session)
        return [
            LedgerAccount(
                code=a["Code"],
                name=a.get("Name") or a["Code"],
                revenue=a.get("Class") == "REVENUE",
                expense=a.get("Class") == "EXPENSE",
            )
            for a in body.get("Accounts") or []
            if a.get("Code") and a.get("Status", "ACTIVE") == "ACTIVE"
        ]

    async def tax_rates(self, session: Session) -> list[TaxRate]:
        body = await self._api("GET", "/TaxRates", session)
        rates = []
        for r in body.get("TaxRates") or []:
            rate = _decimal(r.get("EffectiveRate"))
            if rate is None or not r.get("TaxType") or r.get("Status", "ACTIVE") != "ACTIVE":
                continue
            rates.append(
                TaxRate(
                    code=r["TaxType"],
                    name=r.get("Name") or r["TaxType"],
                    rate=rate,
                    revenue=bool(r.get("CanApplyToRevenue")),
                    expense=bool(r.get("CanApplyToExpenses")),
                )
            )
        return rates

    # --- Contacts ---------------------------------------------------------------------

    async def find_contact(self, session: Session, name: str) -> str | None:
        """An active contact with exactly this name (Xero keeps names unique)."""
        quoted = name.replace("\\", "\\\\").replace('"', '\\"')
        body = await self._api("GET", "/Contacts", session, params={"where": f'Name=="{quoted}"'})
        for c in body.get("Contacts") or []:
            if (c.get("Name") or "").strip().lower() == name.strip().lower():
                return c["ContactID"]
        return None

    async def create_contact(self, session: Session, contact: ContactData, key: str) -> str:
        data: dict[str, Any] = {"Name": contact.name}
        if contact.email:
            data["EmailAddress"] = contact.email
        if contact.tax_id:
            data["TaxNumber"] = contact.tax_id
        if contact.phone:
            data["Phones"] = [{"PhoneType": "DEFAULT", "PhoneNumber": contact.phone}]
        body = await self._api("PUT", "/Contacts", session, json={"Contacts": [data]}, key=key)
        return body["Contacts"][0]["ContactID"]

    # --- Invoices and bills -----------------------------------------------------------

    async def create_document(
        self, session: Session, document: AccountingDocument, key: str
    ) -> PostedDocument:
        invoice: dict[str, Any] = {
            "Type": _KIND[document.kind],
            "Contact": {"ContactID": document.contact_id},
            "Date": document.issue_date.isoformat(),
            "CurrencyCode": document.currency,
            "Status": _STATUS[document.post_as],
            "LineAmountTypes": "Exclusive",
            "LineItems": [
                {
                    "Description": line.description,
                    "Quantity": _amount(line.quantity),
                    "UnitAmount": _amount(line.unit_price),
                    "AccountCode": line.account_code,
                    "TaxType": line.tax_code,
                }
                for line in document.lines
            ],
        }
        if document.due_date:
            invoice["DueDate"] = document.due_date.isoformat()
        if document.number:
            invoice["InvoiceNumber"] = document.number
        if document.reference:
            invoice["Reference"] = document.reference[:255]
        body = await self._api("PUT", "/Invoices", session, json={"Invoices": [invoice]}, key=key)
        return _posted(body["Invoices"][0])

    async def void_document(self, session: Session, document_id: str) -> PostedDocument:
        """Void an approved document; delete a draft. Paid ones need a person."""
        current = _posted(
            (await self._api("GET", f"/Invoices/{document_id}", session))["Invoices"][0]
        )
        if current.status in ("VOIDED", "DELETED"):
            return current
        if current.status == "PAID":
            raise AccountingError(
                "It is paid in Xero. Remove the payment there before it can be voided."
            )
        target = "DELETED" if current.status in ("DRAFT", "SUBMITTED") else "VOIDED"
        body = await self._api(
            "POST",
            f"/Invoices/{document_id}",
            session,
            json={"Invoices": [{"InvoiceID": document_id, "Status": target}]},
        )
        return _posted(body["Invoices"][0])

    # --- HTTP -------------------------------------------------------------------------

    def _basic_auth(self) -> dict[str, str]:
        raw = f"{self._client_id}:{self._client_secret}".encode()
        return {"Authorization": "Basic " + base64.b64encode(raw).decode()}

    async def _token(self, form: dict[str, str]) -> Grant:
        try:
            res = await self._http.post(TOKEN_URL, data=form, headers=self._basic_auth())
        except httpx.HTTPError as exc:
            raise AccountingError("Xero sign-in did not respond.", retryable=True) from exc
        body = _json(res)
        if res.status_code >= 500:
            raise AccountingError("Xero sign-in is unavailable.", retryable=True)
        if res.status_code != 200:
            reason = _error_message(body) or f"HTTP {res.status_code}"
            # invalid_grant: the refresh token expired (60 days unused) or was revoked.
            raise AccountingError(f"Xero refused the sign-in ({reason}).", revoked=True)
        return Grant(
            access_token=body["access_token"],
            refresh_token=body["refresh_token"],
            expires_at=datetime.now(UTC) + timedelta(seconds=int(body.get("expires_in", 1800))),
        )

    async def _api(
        self,
        method: str,
        path: str,
        session: Session,
        *,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        key: str | None = None,
    ) -> dict[str, Any]:
        return await self._send(
            method,
            f"{API}{path}",
            session.access_token,
            tenant=session.tenant_id,
            params=params,
            json=json,
            key=key,
        )

    async def _send(
        self,
        method: str,
        url: str,
        access_token: str,
        *,
        tenant: str | None,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        key: str | None = None,
    ) -> Any:
        headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
        if tenant:
            headers["xero-tenant-id"] = tenant
        if key:
            headers["Idempotency-Key"] = key
        try:
            res = await self._http.request(method, url, params=params, json=json, headers=headers)
        except httpx.HTTPError as exc:
            raise AccountingError("Xero did not respond.", retryable=True) from exc
        if res.status_code in (200, 201, 204):
            return _json(res) if res.content else {}
        body = _json(res)
        detail = _error_message(body)
        if res.status_code == 429:
            retry_after = _decimal(res.headers.get("retry-after"))
            raise AccountingError(
                "Xero's rate limit was reached; it will be retried.",
                retryable=True,
                retry_after=float(retry_after) if retry_after is not None else None,
            )
        if res.status_code >= 500:
            raise AccountingError("Xero is unavailable; it will be retried.", retryable=True)
        if res.status_code in (401, 403):
            raise AccountingError(
                "Xero refused access: the connection was removed or lacks a permission. "
                "Reconnect Xero.",
                revoked=True,
            )
        if res.status_code == 404:
            raise AccountingError("Xero has no such record.")
        raise AccountingError(f"Xero refused it: {detail or f'HTTP {res.status_code}'}")


def _json(res: httpx.Response) -> Any:
    try:
        return res.json()
    except ValueError:
        return None


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _posted(invoice: dict[str, Any]) -> PostedDocument:
    return PostedDocument(
        id=invoice["InvoiceID"],
        number=invoice.get("InvoiceNumber") or None,
        status=invoice.get("Status", ""),
        total=_decimal(invoice.get("Total")),
    )
