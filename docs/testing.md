# Testing

How LedgerPilot is tested, and where each part of plan §11 is covered.

## Running

```bash
cd backend
uv run pytest            # everything, about 1.5 minutes
uv run pytest -k concurrency tests/test_concurrency.py   # one area
uv run ruff check . && uv run ruff format --check .

# the same suite against Postgres (CI does this; any empty database works)
docker run -d --name lp-test-pg -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=t -p 55432:5432 postgres:17-alpine
TEST_DATABASE_URL=postgresql+asyncpg://test:test@localhost:55432/t uv run pytest

cd frontend
npx tsc --noEmit && npm run lint && npm run build
```

## How the tests are built

- **The real app, fake outside world.** API tests run the FastAPI app end to end on a temporary SQLite database. Every external service is an in-memory fake behind `httpx.MockTransport`, close enough to the real API that the production client code runs unchanged:
  - Google Sheets, Drive and Gmail: `tests/fake_google_apis.py`;
  - Slack and Meta: `tests/fake_channel_apis.py`;
  - Xero: `tests/fake_xero.py`.
- **No billed AI calls.** The document reader and the copilot are replaced by `FakeReader` and `FakeCopilot`, which return what each test queues (`tests/support.py`).
- **Pure rules are tested directly.** Money, tax and matching, approvals, copilot parsing, channel intake, accounting mapping and consistency rules are pure functions with their own tests.
- **Background jobs run on demand.** The `jobs` fixture runs every due job in the app's own event loop, so a test can assert on the state before and after.
- **Two databases.** By default each test gets a fresh SQLite file. With `TEST_DATABASE_URL` set, each test starts from an empty Postgres schema, which exercises the advisory write lock and Postgres SQL. This run found a migration that only worked on SQLite.
- **Concurrency is real.** `tests/test_concurrency.py` sends requests at the same moment through an async client on the app's event loop. They interleave at every await (database, fake Google, locks).

## Plan §11 coverage

### Functional
| Area | Tests |
|---|---|
| Google authentication | `test_auth.py`, `test_google_oauth.py` |
| Organisation creation, team, roles | `test_organizations.py`, `test_team.py` |
| Spreadsheet provisioning and repair | `test_spreadsheet_provisioning.py`, `test_sheets_repository.py` |
| CRUD (customers, vendors, invoices, expenses) | `test_finance_api.py`, `test_finance_services.py` |
| Document upload, OCR and AI extraction (fake reader), review | `test_documents_api.py`, `test_document_rules.py`, `test_claude_adapters.py` |
| Financial validation | `test_finance_rules.py`, `test_finance_services.py` |
| Approval workflows | `test_approvals_api.py`, `test_approvals_service.py`, `test_approval_rules.py` |
| Copilot | `test_copilot_api.py`, `test_copilot_rules.py` |
| Message processing (Gmail, Slack, WhatsApp) | `test_channels_api.py`, `test_channel_rules.py` |
| Accounting synchronisation | `test_accounting.py` |
| Overview | `test_overview_api.py` |
| Pilot feedback and usage report | `test_feedback.py` |
| Google API clients, connected integrations | `test_google_api.py`, `test_integrations.py` |

### Concurrency
| Case | Test |
|---|---|
| Simultaneous invoice creation: distinct numbers, no lost rows | `test_concurrency.py::test_simultaneous_invoices_get_distinct_numbers` |
| One idempotency key sent five times at once: one invoice | `test_concurrency.py::test_one_idempotency_key_creates_one_invoice` |
| Concurrent spreadsheet updates: one edit wins, the rest get 409 | `test_concurrency.py::test_competing_edits_one_wins` |
| Multiple approval attempts: applied once | `test_concurrency.py::test_multiple_approval_attempts_apply_once` |
| Duplicate document uploads: one document, one file in Drive | `test_concurrency.py::test_duplicate_uploads_keep_one_document` |
| Duplicate message delivery: one job, one message | `test_concurrency.py::test_duplicate_webhook_delivery_is_one_message` |
| Duplicate enqueues of one key | `test_jobs.py::test_concurrent_enqueues_of_one_key_make_one_job` |
| Worker retries and competing workers | `test_jobs.py` (backoff, leases, `test_competing_workers_run_each_job_once`), `test_accounting.py` (lost answers, outages) |

### Security
| Control | Test |
|---|---|
| Every route needs a session; no route reaches another organisation | `test_access_control.py` (generated from the OpenAPI schema) |
| Sessions: revocation, idle timeout, device list, sign-out of others | `test_auth.py` |
| Encryption, key rotation, signed state | `test_security.py` |
| Rate limits (in memory and in Redis, shared, failing open), log redaction, error-monitoring privacy | `test_security.py` |
| Security headers, body size limits | `test_health.py` |
| Webhook signatures, tokens never in the sheet | `test_channels_api.py` |
| Error envelope hides internals | `test_errors.py` |

### Reliability
| Feature | Test |
|---|---|
| Backups, restore, permissions, retention, pausing accounting | `test_maintenance.py` |
| Integrity checks (rows, references, totals) | `test_maintenance.py`, `test_spreadsheet_provisioning.py` |
| Job monitoring, retry, `/health/jobs` | `test_maintenance.py` |
| Housekeeping | `test_maintenance.py` |
| Migrations apply to an empty database | `test_migrations.py` |

## Not covered yet
- **Real provider APIs.** Google, Slack, Meta, Xero and Claude are faked. Each has a setup guide in [setup/](setup/), and the owner's first connection is the live test.
- **Frontend unit or browser tests.** The frontend is checked by the type checker, the linter and the production build. Browser end-to-end tests (e.g. Playwright against the fakes) are a Phase 12 candidate.
- **The deployment itself** is checked by hand (production-readiness.md lists what was run). CI builds both images.
- **Load tests.** The Sheets API quota (per user per minute) is the expected limit, before the server.
