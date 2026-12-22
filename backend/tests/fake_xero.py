"""A fake Xero (identity service + Accounting API) for tests.

Keeps contacts and invoices in memory, honours `Idempotency-Key` (a repeated
key returns the first answer), rotates refresh tokens like Xero, and can be
told to fail: `fail_next` answers the next data call with a status code,
`lose_next_create` creates the invoice but answers 500 (the outcome-unknown
case idempotency exists for).
"""

import base64
import itertools
import json
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs

import httpx2 as httpx

CLIENT_ID = "xero-client"
CLIENT_SECRET = "xero-secret"
GOOD_CODE = "xero-auth-code"
TENANT_ID = "tenant-1"


class FakeXero:
    def __init__(self) -> None:
        self.accounts = [
            {"Code": "200", "Name": "Sales", "Class": "REVENUE", "Status": "ACTIVE"},
            {"Code": "260", "Name": "Other Revenue", "Class": "REVENUE", "Status": "ACTIVE"},
            {"Code": "429", "Name": "General Expenses", "Class": "EXPENSE", "Status": "ACTIVE"},
            {"Code": "463", "Name": "IT Software", "Class": "EXPENSE", "Status": "ACTIVE"},
            {"Code": "090", "Name": "Bank", "Class": "ASSET", "Status": "ACTIVE"},
        ]
        self.tax_rates = [
            _rate("OUTPUT18", "GST 18% on sales", "18.0000", revenue=True),
            _rate("INPUT18", "GST 18% on purchases", "18.0000", expense=True),
            _rate("NONE", "No tax", "0.0000", revenue=True, expense=True),
        ]
        self.tenants = [
            {
                "id": "conn-1",
                "tenantId": TENANT_ID,
                "tenantName": "Acme Books",
                "tenantType": "ORGANISATION",
                "updatedDateUtc": "2026-12-21T10:00:00",
            }
        ]
        self.contacts: dict[str, dict[str, Any]] = {}
        self.invoices: dict[str, dict[str, Any]] = {}
        self.calls: list[str] = []
        self.revoked: list[str] = []
        self.deleted_connections: list[str] = []
        self.fail_next: int | None = None
        self.lose_next_create = False
        self.refresh_refused = False
        self._ids = itertools.count(1)
        self._keys: dict[str, tuple[int, Any]] = {}
        self._access = ""
        self._refresh = ""

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def expire_access_token(self) -> None:
        self._access = "expired"

    # --- Dispatch ---------------------------------------------------------------------

    def handle(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        self.calls.append(f"{request.method} {path}")
        if host == "identity.xero.com":
            return self._identity(request)
        if host != "api.xero.com":
            return httpx.Response(404)
        if request.headers.get("authorization") != f"Bearer {self._access}" or not self._access:
            return httpx.Response(401, json={"Title": "Unauthorized"})
        if path.startswith("/Connections"):
            return self._connections(request)
        if request.headers.get("xero-tenant-id") != TENANT_ID:
            return httpx.Response(403, json={"Title": "Forbidden"})
        if self.fail_next is not None:
            code, self.fail_next = self.fail_next, None
            return httpx.Response(code, json={"Message": "fake failure"})
        key = request.headers.get("idempotency-key")
        if key and key in self._keys:
            code, body = self._keys[key]
            return httpx.Response(code, json=body)
        response = self._accounting(request, path.removeprefix("/api.xro/2.0"))
        if key:
            self._keys[key] = (response.status_code, json.loads(response.content or b"null"))
        if self.lose_next_create and request.method == "PUT" and path.endswith("/Invoices"):
            # Done (and remembered under the key), but the answer never arrives.
            self.lose_next_create = False
            return httpx.Response(500, json={"Message": "lost"})
        return response

    def _identity(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/connect/revocation":
            self.revoked.append(parse_qs(request.content.decode())["token"][0])
            return httpx.Response(200)
        expected = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
        if request.headers.get("authorization") != f"Basic {expected}":
            return httpx.Response(401, json={"error": "invalid_client"})
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        if form["grant_type"] == "authorization_code":
            ok = form.get("code") == GOOD_CODE
        else:
            ok = not self.refresh_refused and form.get("refresh_token") == self._refresh
        if not ok:
            return httpx.Response(400, json={"error": "invalid_grant"})
        n = next(self._ids)
        self._access, self._refresh = f"access-{n}", f"refresh-{n}"  # rotates every time
        return httpx.Response(
            200,
            json={
                "access_token": self._access,
                "refresh_token": self._refresh,
                "expires_in": 1800,
                "token_type": "Bearer",
            },
        )

    def _connections(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=self.tenants)
        self.deleted_connections.append(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(204)

    # --- Accounting API ---------------------------------------------------------------

    def _accounting(self, request: httpx.Request, path: str) -> httpx.Response:
        method = request.method
        if path == "/Accounts":
            return httpx.Response(200, json={"Accounts": self.accounts})
        if path == "/TaxRates":
            return httpx.Response(200, json={"TaxRates": self.tax_rates})
        if path == "/Contacts" and method == "GET":
            where = request.url.params.get("where", "")
            name = where.removeprefix('Name=="').removesuffix('"').replace('\\"', '"')
            found = [c for c in self.contacts.values() if c["Name"] == name]
            return httpx.Response(200, json={"Contacts": found})
        if path == "/Contacts" and method == "PUT":
            (data,) = json.loads(request.content)["Contacts"]
            if any(c["Name"] == data["Name"] for c in self.contacts.values()):
                return _validation(f"The contact name {data['Name']} is already assigned.")
            contact = {**data, "ContactID": f"contact-{next(self._ids)}"}
            self.contacts[contact["ContactID"]] = contact
            return httpx.Response(200, json={"Contacts": [contact]})
        if path == "/Invoices" and method == "PUT":
            return self._create_invoice(json.loads(request.content)["Invoices"][0])
        if path.startswith("/Invoices/"):
            invoice_id = path.removeprefix("/Invoices/")
            invoice = self.invoices.get(invoice_id)
            if invoice is None:
                return httpx.Response(404)
            if method == "POST":
                invoice["Status"] = json.loads(request.content)["Invoices"][0]["Status"]
            return httpx.Response(200, json={"Invoices": [invoice]})
        return httpx.Response(404)

    def _create_invoice(self, data: dict[str, Any]) -> httpx.Response:
        if data["Contact"]["ContactID"] not in self.contacts:
            return _validation("Contact not found.")
        codes = {a["Code"] for a in self.accounts}
        rates = {r["TaxType"]: Decimal(r["EffectiveRate"]) for r in self.tax_rates}
        total = Decimal(0)
        for line in data["LineItems"]:
            if line["AccountCode"] not in codes:
                return _validation(f"Account code '{line['AccountCode']}' is not a valid code.")
            if line["TaxType"] not in rates:
                return _validation(f"The TaxType code '{line['TaxType']}' does not exist.")
            net = Decimal(str(line["Quantity"])) * Decimal(str(line["UnitAmount"]))
            total += net + (net * rates[line["TaxType"]] / 100).quantize(Decimal("0.01"))
        number = data.get("InvoiceNumber")
        if data["Type"] == "ACCREC" and any(
            i.get("InvoiceNumber") == number and i["Type"] == "ACCREC"
            for i in self.invoices.values()
        ):
            return _validation("Invoice # must be unique.")
        invoice = {**data, "InvoiceID": f"inv-{next(self._ids)}", "Total": float(total)}
        self.invoices[invoice["InvoiceID"]] = invoice
        return httpx.Response(200, json={"Invoices": [invoice]})


def _rate(code: str, name: str, rate: str, *, revenue=False, expense=False) -> dict[str, Any]:
    return {
        "TaxType": code,
        "Name": name,
        "EffectiveRate": rate,
        "Status": "ACTIVE",
        "CanApplyToRevenue": revenue,
        "CanApplyToExpenses": expense,
    }


def _validation(message: str) -> httpx.Response:
    return httpx.Response(
        400,
        json={
            "ErrorNumber": 10,
            "Type": "ValidationException",
            "Message": "A validation exception occurred",
            "Elements": [{"ValidationErrors": [{"Message": message}]}],
        },
    )
