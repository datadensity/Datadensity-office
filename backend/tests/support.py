"""Test doubles and flow helpers shared by the test modules."""

import hashlib
import re
import uuid
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.copilot.understanding import CopilotUnavailable, Turn, Understanding
from app.core.errors import AuthenticationError
from app.documents.extraction import Extraction, ReadError
from app.integrations.google_api import GoogleReauthRequired
from app.integrations.google_oauth import DRIVE_FILE_SCOPE, GoogleIdentity, TokenResponse
from app.mail_memory.text import EMBEDDING_DIMENSIONS
from app.models.accounting import SyncRecord
from app.models.approvals import ApprovalRequest
from app.models.banking import BankAccount, BankTransaction
from app.models.contacts import Customer, Vendor
from app.models.documents import Document
from app.models.employees import Employee
from app.models.expenses import Expense
from app.models.invoices import Invoice
from app.models.lines import ExpenseItem, InvoiceItem
from app.models.messages import Message
from app.models.payroll import PayrollRun, Payslip
from app.models.reimbursements import Reimbursement
from app.services.finance.context import FinanceContext
from app.storage.locks import LocalWriteLock
from app.storage.memory import InMemoryRepository

FRONTEND = "http://localhost:3000"
API = "/api/v1"
LOGIN_SCOPES = frozenset({"openid", "https://www.googleapis.com/auth/userinfo.email"})


class FakeGoogle:
    """Stands in for GoogleOAuthClient; tests set what Google 'returns'."""

    def __init__(self) -> None:
        self.identity = identity("sub-ada", "ada@example.com")
        self.scopes: frozenset[str] = LOGIN_SCOPES
        self.refresh_token: str | None = None
        self.revoked: list[str] = []
        self.dead_grants: set[str] = set()  # refresh tokens Google now rejects
        self.last_authorization: dict[str, Any] = {}

    def authorization_url(self, **kwargs: Any) -> str:
        self.last_authorization = kwargs
        return "https://accounts.google.test/auth?" + urlencode({"state": kwargs["state"]})

    async def exchange_code(self, code: str, code_verifier: str) -> TokenResponse:
        if code == "rejected":
            raise AuthenticationError("Google rejected the sign-in request")
        return TokenResponse(
            access_token="access",
            id_token="id-token",
            refresh_token=self.refresh_token,
            scopes=self.scopes,
            expires_in=3600,
        )

    async def refresh_access_token(self, refresh_token: str) -> tuple[str, int]:
        if refresh_token in self.dead_grants:
            raise GoogleReauthRequired("Google access has expired. Reconnect Google Drive.")
        return f"access-{refresh_token}", 3600

    async def verify_id_token(self, id_token: str) -> GoogleIdentity:
        return self.identity

    async def revoke(self, token: str) -> None:
        self.revoked.append(token)

    async def aclose(self) -> None:
        pass


def identity(sub: str, email: str, verified: bool = True) -> GoogleIdentity:
    return GoogleIdentity(sub=sub, email=email, email_verified=verified, name=email, picture=None)


def migrate(database_url: str) -> None:
    cfg = Config("alembic.ini")
    cfg.attributes["database_url"] = database_url
    cfg.attributes["skip_logging"] = True
    command.upgrade(cfg, "head")


def _state_from(location: str) -> str:
    return parse_qs(urlparse(location).query)["state"][0]


def sign_in(
    client: TestClient, google: FakeGoogle, sub: str = "sub-ada", email: str = "ada@example.com"
):
    """Runs the full login flow; leaves the session cookie in the client's jar."""
    client.cookies.clear()
    google.identity = identity(sub, email)
    google.scopes = LOGIN_SCOPES
    start = client.get(f"{API}/auth/google/login", follow_redirects=False)
    return client.get(
        f"{API}/auth/google/callback",
        params={"code": "ok", "state": _state_from(start.headers["location"])},
        follow_redirects=False,
    )


def connect_google(
    client: TestClient,
    google: FakeGoogle,
    *,
    scopes: frozenset[str] = LOGIN_SCOPES | {DRIVE_FILE_SCOPE},
    refresh_token: str | None = "refresh-1",
):
    google.scopes = scopes
    google.refresh_token = refresh_token
    start = client.get(f"{API}/integrations/google/connect", follow_redirects=False)
    return client.get(
        f"{API}/auth/google/callback",
        params={"code": "ok", "state": _state_from(start.headers["location"])},
        follow_redirects=False,
    )


NEW_ORG = {"name": "Acme Labs", "base_currency": "INR", "timezone": "Asia/Kolkata"}


def setup_org(client: TestClient, google: FakeGoogle, *, connect: bool = True) -> dict[str, Any]:
    """Signed-in owner with an organisation (and, by default, Drive connected)."""
    sign_in(client, google)
    if connect:
        connect_google(client, google)
    return client.post(f"{API}/organizations", json=NEW_ORG).json()


class FakeReader:
    """Stands in for the AI document reader. Tests queue what it 'reads' (an
    Extraction, or a ReadError to raise); it records what it was given."""

    def __init__(self) -> None:
        self.results: list[Extraction | ReadError] = []
        self.calls: list[tuple[str, int, str]] = []  # (mime type, size, organisation)

    async def read(
        self, content: bytes, mime_type: str, *, organization_name: str, base_currency: str
    ) -> Extraction:
        self.calls.append((mime_type, len(content), organization_name))
        if not self.results:
            raise ReadError("No fake result queued", retryable=False)
        result = self.results.pop(0)
        if isinstance(result, ReadError):
            raise result
        return result


class FakeCopilot:
    """Stands in for the copilot's model. Tests queue its readings
    (Understanding or CopilotUnavailable) and answers (str or CopilotUnavailable)."""

    def __init__(self) -> None:
        self.readings: list[Understanding | CopilotUnavailable] = []
        self.answers: list[str | CopilotUnavailable] = []
        self.calls: list[dict[str, Any]] = []

    async def understand(self, message: str, history: list[Turn], *, context: str) -> Understanding:
        call = {"call": "understand", "message": message, "history": history, "context": context}
        self.calls.append(call)
        if not self.readings:
            raise CopilotUnavailable("No fake reading queued")
        result = self.readings.pop(0)
        if isinstance(result, CopilotUnavailable):
            raise result
        return result

    async def answer(self, question: str, findings: str, *, context: str) -> str:
        self.calls.append({"call": "answer", "question": question, "findings": findings})
        if not self.answers:
            raise CopilotUnavailable("No fake answer queued")
        result = self.answers.pop(0)
        if isinstance(result, CopilotUnavailable):
            raise result
        return result


def memory_context(
    organization_id: uuid.UUID,
    *,
    is_manager: bool = True,
    base_currency: str = "INR",
    actor: str = "user:test",
) -> FinanceContext:
    """A finance context on in-memory storage (business rules without Google)."""
    return FinanceContext(
        organization_id=organization_id,
        base_currency=base_currency,
        timezone="Asia/Kolkata",
        is_manager=is_manager,
        lock=LocalWriteLock(),
        customers=InMemoryRepository[Customer]("Customer"),
        vendors=InMemoryRepository[Vendor]("Vendor"),
        invoices=InMemoryRepository[Invoice]("Invoice"),
        invoice_items=InMemoryRepository[InvoiceItem]("InvoiceItem"),
        expenses=InMemoryRepository[Expense]("Expense"),
        expense_items=InMemoryRepository[ExpenseItem]("ExpenseItem"),
        documents=InMemoryRepository[Document]("Document"),
        approvals=InMemoryRepository[ApprovalRequest]("ApprovalRequest"),
        messages=InMemoryRepository[Message]("Message"),
        accounting=InMemoryRepository[SyncRecord]("SyncRecord"),
        bank_accounts=InMemoryRepository[BankAccount]("BankAccount"),
        bank_transactions=InMemoryRepository[BankTransaction]("BankTransaction"),
        employees=InMemoryRepository[Employee]("Employee"),
        reimbursements=InMemoryRepository[Reimbursement]("Reimbursement"),
        payroll_runs=InMemoryRepository[PayrollRun]("PayrollRun"),
        payslips=InMemoryRepository[Payslip]("Payslip"),
        actor=actor,
    )


class FakeEmbedder:
    """Stands in for Voyage AI. A word becomes one dimension, and words in the same
    CONCEPTS group share it, so "rent agreement" is near "lease deed" although no
    word is the same: enough to show search by meaning working."""

    CONCEPTS = (
        ("rent", "rental", "lease", "tenancy", "landlord"),
        ("agreement", "deed", "contract"),
        ("laptop", "macbook", "notebook", "computer"),
    )

    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []
        self.fail: Exception | None = None

    def _dimension(self, word: str) -> int:
        for index, group in enumerate(self.CONCEPTS):
            if word in group:
                return index
        return len(self.CONCEPTS) + int(hashlib.sha256(word.encode()).hexdigest(), 16) % (
            EMBEDDING_DIMENSIONS - len(self.CONCEPTS)
        )

    async def embed(self, texts, kind):
        self.calls.append((kind, len(texts)))
        if self.fail is not None:
            raise self.fail
        out = []
        for text in texts:
            vector = [0.0] * EMBEDDING_DIMENSIONS
            for word in re.findall(r"[a-z]+", text.lower()):
                dimension = self._dimension(word)
                vector[dimension] += 5.0 if dimension < len(self.CONCEPTS) else 1.0
            out.append(vector)
        return out
