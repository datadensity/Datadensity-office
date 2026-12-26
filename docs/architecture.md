# Architecture

The system design is in [plan.md §3](plan.md). This document describes **the code as it exists** and the rules for extending it.

## Repository layout

```text
finance/
├── backend/                 FastAPI service (deployable)
│   ├── app/
│   │   ├── main.py          create_app() factory; wiring only
│   │   ├── runtime.py       long-lived objects shared by the API and the worker
│   │   ├── worker.py        standalone background worker (python -m app.worker)
│   │   ├── cli.py           developer commands (key generation)
│   │   ├── core/            config, logging, errors, middleware, security (no business logic)
│   │   ├── api/
│   │   │   ├── router.py    mounts every feature router under /api/v1
│   │   │   ├── deps.py      dependency providers (db session, services, current user)
│   │   │   ├── cookies.py   every Set-Cookie goes through here
│   │   │   ├── schemas/     request/response models, shared between routes
│   │   │   └── routes/      one module per feature: thin HTTP adapters
│   │   ├── db/              platform database: SQLAlchemy base, tables, engine (D-009)
│   │   ├── approvals/       pure approval rules: state machine, policy, snapshots/fingerprints, checks
│   │   ├── channels/        pure channel rules: incoming message, intake rules, payload parsing, notices
│   │   ├── integrations/    clients for external services (Google OAuth/Drive/Gmail, Slack, WhatsApp,
│   │   │                    Claude reader and copilot, webhook signatures)
│   │   ├── copilot/         pure copilot rules: understanding schema, drafts, read-only queries
│   │   ├── documents/       pure document rules: upload checks, extraction schema, review, proposals
│   │   ├── finance/         pure finance rules: money, currency, lifecycle, matching
│   │   ├── jobs/            durable job queue + worker (D-023)
│   │   ├── models/          business-record base (BaseRecord) for Sheets-backed entities
│   │   ├── services/        business logic; framework-agnostic
│   │   └── storage/         Repository protocol + implementations (business records)
│   ├── migrations/          Alembic migrations for the platform database
│   ├── tests/               API tests; e2e_server.py runs the app with fakes for the browser tests
│   ├── pyproject.toml, uv.lock, alembic.ini, Dockerfile, .env.example
├── frontend/                Next.js app (deployable)
│   ├── e2e/                 Playwright browser tests, one file per flow (D-054)
│   └── src/
│       ├── proxy.ts         redirects to /login when there is no session cookie
│       ├── app/             routes: (app)/ signed-in shell, (auth)/ login + onboarding
│       │   └── <route>/_components/   client components used only by that route
│       ├── components/
│       │   ├── ui/          primitives: no data fetching, no app knowledge
│       │   ├── layout/      shell pieces: sidebar, account menu, section frame
│       │   ├── session/     SessionProvider + useSession / useOrganization
│       │   ├── organization/, integrations/, channels/, copilot/   feature components shared by several routes
│       │   └── system/      app-wide widgets (API status)
│       └── lib/             navigation config, API client modules, helpers
├── deploy/render/           production image (app + API in one container)
├── docs/                    plan, progress, setup, decisions, this file
├── render.yaml              Render Blueprint (production)
├── docker-compose.yml       local stack in Docker (Postgres, Redis, worker)
└── docker-compose.dev.yml   hot-reload override
```

Create folders when the first file needs them, not before. Background work lives in `app/jobs/` (D-023), the copilot lives in `app/copilot/` plus `services/copilot.py` (D-026), approvals live in `app/approvals/` plus `services/approvals/` (D-027), and channels live in `app/channels/` plus `services/channels/` (D-029–D-031).

## Two kinds of data

| | Platform data | Business records |
|---|---|---|
| What | users, sessions, Google credentials, organisations (with approval policy), memberships, invitations, jobs, channel connections (encrypted tokens), member identities on channels, approval notices sent, the company memory (D-056, D-058), copilot chats (D-057) | customers, vendors, invoices, expenses, documents, messages, approvals, audit log |
| Where | SQL database (`backend/app/db/`), SQLite locally, Postgres in production | the organisation's own Google Spreadsheet |
| Access | services use SQLAlchemy `AsyncSession` directly | services use `Repository[T]` (`storage/`) |
| Schema changes | Alembic migration in `backend/migrations/versions/` | `storage/schema.py` (additive only, except retired empty tabs; bump `SCHEMA_VERSION`) |

## Authentication

```text
Browser ──GET /auth/google/login──▶ API ──302──▶ Google (openid email profile, PKCE)
Google ──302 /auth/google/callback?code&state──▶ API
   API: check state == signed cookie, exchange code, verify ID token,
        upsert user, create session ──302 + Set-Cookie lp_session──▶ frontend /dashboard
Frontend: SessionProvider ── GET /auth/me (cookie) ──▶ user + organisations
```

- Drive access is a second grant via `GET /integrations/google/connect` (offline, `drive.file`). Same callback URL; the signed state cookie says which flow it is.
- Callback failures redirect to the frontend with `?error=<code>` (`OAuthErrorCode` in `services/auth_service.py`; messages in `frontend/src/lib/oauth-errors.ts`).
- Routes needing a user take `CurrentUserDep` (401 if not signed in). Organisation routes call `OrganizationService.get_membership(user, org_id, roles=...)`: 404 for non-members, 403 for insufficient role.
- State-changing requests from a disallowed `Origin` get 403 (`OriginCheckMiddleware`).
- Every DB transaction commits **before** the response is sent (`DbDep` uses `Depends(scope="function")`).

## Spreadsheet storage

```text
service ──▶ SheetsRepository[T] ──▶ SheetsClient ──▶ GoogleApi (httpx, retries, token refresh)
                 │  codec.py: model ⇄ row (by header name), row_hash          │
                 │  WriteLock (per org) + IdempotencyStore (platform DB)      └─▶ GoogleAccessTokens
                 └─ AuditLog append (best-effort)                                  (owner's refresh token)
```

| Piece | File | Role |
|---|---|---|
| Google HTTP | `integrations/google_api.py` | One `request()` for Sheets and Drive: backoff on 429/5xx, one token re-mint on 401, typed errors (`GoogleReauthRequired` → 409 `google_reauth_required`). A revoked grant deletes the stored credential. |
| Drive | `integrations/google_drive.py` | Create folder / spreadsheet (`drive.file` only), look up a file. |
| Layout | `storage/schema.py` | Tabs, column order, `sheetId`s, which columns show, header labels, `SCHEMA_VERSION`, `STYLE_VERSION` (D-045). |
| Encoding | `storage/codec.py` | A1 ranges, value encoding (D-014), `row_hash`. |
| Records | `storage/sheets_repository.py` | `Repository[T]` on a tab: get/list/create/update with version checks, idempotency, find-before-retry appends (D-016). |
| Provisioning | `storage/sheets_provisioner.py` | `plan_repair` (pure) + apply; create-or-repair (D-015). |
| Integrity | `storage/integrity.py` | Read-only scan: duplicate or bad ids, wrong organisation, manual edits. |
| Orchestration | `services/spreadsheet_service.py` | Status, provision, integrity, `repository()` factory for Phase 4 services. |

API (all under `/api/v1/organizations/{id}/spreadsheet`): `GET` status (any member), `POST` create-or-repair (owners and admins), `POST /integrity-check` (any member). The spreadsheet always uses the **owner's** Google grant. Tests run against an in-memory fake of the Sheets/Drive REST APIs with fault injection (`tests/fake_google_apis.py`).

## Backend layering

```text
HTTP request
  → api/routes/<feature>.py     validate input (Pydantic), call a service, shape the response
  → services/<feature>_service  business rules, calculations (Decimal), validation, audit events
  → storage (Repository[T])     persistence only; no business rules
```

Rules:
- **Routes are thin.** No business logic, no storage calls.
- **Services never import FastAPI.** They raise `AppError` subclasses (`core/errors.py`) and are callable from workers.
- **Storage is behind `Repository[T]`** (`storage/base.py`). Services receive a repository; they do not know if it is Sheets, Postgres or memory.
- **Every record** extends `models.base.BaseRecord`: UUID `id`, `organization_id`, timestamps, `version`, `status`, `source`, `external_id`.
- **Every read is scoped by `organization_id`.**
- **Updates pass `expected_version`**; stale writes raise `ConflictError`.
- **Money uses `Decimal`**, never `float`.
- **Configuration** comes only from `core/config.py` (`Settings`). Routes get it through `SettingsDep`.
- **Dependencies are provided in `api/deps.py`** so tests can override them.

## Finance layer (Phase 4)

```text
api/routes/{contacts,invoices,expenses,finance}.py      thin; request bodies are the service inputs
  → services/finance/                                   one FinanceContext per request (org, role, lock, repositories)
      contacts.py  invoices.py  expenses.py  summary.py  lines.py (line sets, D-018)  inputs.py (validation)
  → finance/                                            pure rules, no I/O
      money.py (D-019)  currency.py  lifecycle.py (D-020)  matching.py (D-021)  numbering.py  categories.py
  → Repository[T]                                       Sheets in production, memory in tests
```

- `SpreadsheetService.finance_context(membership, actor=...)` builds the context; `FinanceDep` in `api/deps.py` provides it for `/organizations/{id}/...`. Any member may read and draft; owners and admins approve, cancel, archive and record payments (enforced in the services).
- Multi-step writes hold the organisation's write lock (re-entrant per task, D-022) for the whole operation.
- Endpoints: `customers`, `vendors` (CRUD, `match`, `archive`/`restore`, `history`), `invoices` (CRUD on drafts, `actions/{action}`, `payments`), `expenses` (CRUD on drafts, `actions/{action}`, `payment-status`), `finance/summary`, and `/reference/finance` (currencies, categories). Updates carry the `version` that was read; creates accept `Idempotency-Key`.
- Tests: `test_finance_rules.py` (pure), `test_finance_services.py` (in-memory), `test_finance_api.py` (HTTP to fake Sheets, including an ambiguous-delete fault).

## Documents and background jobs (Phase 5)

```text
POST /documents  → services/documents/service.py   check (documents/files.py) → Drive (store.py) → Documents row → enqueue
jobs table       → jobs/worker.py → services/documents/processor.py
                     download from Drive → integrations/claude_reader.py (Claude, structured outputs)
                     → save extraction, status NEEDS_REVIEW
GET /documents/{id} → documents/review.py (checks against current books) + documents/proposal.py (draft record)
POST /expenses|/invoices with document_id → record, then back-link (services/finance/document_links.py)
```

- Processing status: QUEUED → PROCESSING → NEEDS_REVIEW → LINKED; failures retry (QUEUED with the error) and end FAILED. Archive is separate (`status`).
- The job processor acts as `system:document-reader` with the owner's Google grant, through `Runtime.open_organization`.
- The worker runs in the API process unless `JOBS_IN_PROCESS=false`; then run `python -m app.worker` (Postgres required for several processes, D-023).
- Tests: `test_document_rules.py` (pure), `test_jobs.py` (queue/worker on SQLite), `test_documents_api.py` (HTTP → fake Drive/Sheets + fake reader; the `jobs` fixture runs due jobs).

## Copilot (Phase 6)

```text
POST /copilot {message, chat_id?} → routes/copilot.py keeps the turn (services/copilot_chats.py)
  → services/copilot.py
  integrations/claude_copilot.py  understand → Understanding JSON (copilot/understanding.py)
  command  → copilot/drafts.py    resolve contact, calculate, validate → Draft (finance API body)
  question → copilot/queries.py   fixed read-only query over the books → QueryResult
             → claude_copilot.answer (findings only; deterministic reply if empty or unavailable)
Confirm (browser) → the normal /customers, /vendors, /invoices, /expenses endpoints
```

- The copilot has no write path. Drafts are saved only by the person, through the same endpoints the forms use (D-026).
- One `AsyncAnthropic` client per process (`integrations/claude.py`) serves the document reader and the copilot. Both models are injectable via `create_app(document_reader=…, copilot_model=…)`.
- Tests: `test_copilot_rules.py` (pure), `test_copilot_api.py` (HTTP with `FakeCopilot`; drafts posted to the real finance API), `test_claude_adapters.py` (real SDK, fake HTTP transport).
- To add a question type: add a `Topic`, a query function in `copilot/queries.py` and a line in the prompt.
- Chats (D-057): `copilot_chats` and `copilot_chat_messages`, private to the person (`services/copilot_chats.py`). The question is committed before the AI call; the reply (the API body as JSON) or the error after it. The model sees the words of the chat's last 10 turns. `GET/DELETE /copilot/chats[/{id}]` and `PUT …/messages/{id}/saved` (what a draft became).

## Approvals (Phase 7)

```text
POST /invoices|/expenses/{id}/actions/submit  → services/approvals/service.py submit
     request (pinned version + fingerprint, approvals/snapshot.py) → record PENDING_APPROVAL
GET  /approvals[/{id}]  → request, record now, checks (approvals/checks.py), source confidence, allowed actions
POST /approvals/{id}/approve → policy (approvals/policy.py) → unchanged? → APPROVED
     → backup job execute_approval (+60 s) → execution.py under the org lock → record APPROVED → COMPLETED
POST /approvals/{id}/reject|withdraw → record back to DRAFT → REJECTED | WITHDRAWN
POST /approvals/{id}/retry   → execution again (also done by the backup job)
Record returned to draft / cancelled → services/finance/approval_links.py → live requests SUPERSEDED
```

- States and allowed steps: `app/approvals/workflow.py` (`advance`, `step`). Every step is appended to the request's `history` and written to AuditLog.
- `services/approvals/targets.py` adapts invoices and expenses (load with lines and counterparty, snapshot, move status with `via_workflow=True`). A new approvable record type is one more `Target`.
- The backup job runs as `system:approvals` through `Runtime.open_organization(actor=…)`.
- Team and policy: `services/organization_service.py` (invite, accept at sign-in, change role, remove, owner-only policy).
- Tests: `test_approval_rules.py` (pure), `test_approvals_service.py` (in-memory, with failure injection and a simulated crash), `test_approvals_api.py` (HTTP → fake Sheets → job worker), `test_team.py`.


## Channels (Phase 8)

```text
Slack  POST /webhooks/slack/events        ┐  signature checked on the raw body
WhatsApp POST /webhooks/whatsapp          ├─ channels/payloads.py → IncomingMessage ─┐
Gmail  gmail_sync job (poller, Check now) ┘  gmail_sync.py (relevant mail only)      │
                                                                                     ▼
process_message job (services/channels/pipeline.py), deduped on the channel's message id
  store Message (Messages tab) → identify sender (gateway.py: member or not)
  → files → DocumentService.upload(source=channel, message_id) → process_document job
  → a member's text → CopilotService → draft (NEEDS_REVIEW, Inbox) | answer
  → reply in the same Slack DM/thread or WhatsApp chat
ApprovalService submit/approve/reject/withdraw → events.py announce → notify_approval job
  → approvers' Slack DMs (buttons) / WhatsApp buttons or template → channel_notifications
Slack POST /webhooks/slack/interactions, WhatsApp button reply → channel_decision job
  → member → ApprovalService.approve/reject as them (same rules) → reply; Slack message updated
```

- `services/channels/gateway.py` is the one interface to the three providers (identify, fetch a file, reply). Their errors become `ChannelFailure(retryable, revoked)`.
- `services/channels/connections.py` (`ChannelDirectory`): connections, encrypted tokens, identities, members (platform DB). `setup.py`: connect/disconnect (owners and admins), Slack install state, WhatsApp checks with Meta, members' own numbers.
- `services/channels/messages.py`: the Inbox. Managers see every message; members see their own. Drafts are confirmed through the finance API, then `resolve` records the outcome.
- Connect flows are browser redirects: Gmail through the shared Google callback (`OAuthPurpose.CONNECT_GMAIL`, `gmail.readonly` added to Drive), Slack through `/integrations/slack/connect` → Slack → `/integrations/slack/callback`.
- Runtime: `channels_http` (one client for Slack and Meta), `ChannelGateway`, four job handlers, and `GmailPoller` next to the worker (API process or `app.worker`).
- Tests: `test_channel_rules.py` (pure), `test_channels_api.py` (signed webhooks → jobs → fake Slack/Meta/Gmail and fake Sheets).

### Adding a platform table

1. Add the model to `db/models.py`.
2. `uv run alembic revision --autogenerate -m "add <thing>"`, then read and tidy the generated file.
3. `tests/test_migrations.py` fails if models and migrations ever disagree.

### Adding a feature module (backend)

1. `models/<entity>.py` — record class extending `BaseRecord`.
2. `services/<entity>_service.py` — class taking a `Repository[<Entity>]`.
3. `api/routes/<entity>.py` — `APIRouter(prefix="/<entities>")`; request/response schemas next to the routes.
4. Provide the service in `api/deps.py`; mount the router in `api/router.py`.
5. Tests in `tests/` using `InMemoryRepository`.

## Overview (Phase 9)

```text
GET /finance/overview   services/finance/overview.py
  asyncio.gather: Invoices, Expenses, Customers, Vendors, Approvals, Documents, Messages (one read each)
  → summary.summarise_records (per currency: invoiced, collected, receivable, overdue, expenses)
  → attention (open approvals, messages and documents waiting; members: their own messages)
  → activity (records at their last change + approval history steps, newest 12)
GET /finance/attention  the three-tab subset, for the sidebar (lib/use-attention.ts)
```

- Activity comes from the records, not the AuditLog tab (D-032).
- Approvals list filters: `open`, `approved` (approved, applying or applied), `rejected`, `execution`, `closed`, `all`.

## Accounting (Phase 10)

```text
app/accounting/            provider-neutral: adapter.py (protocol, dataclasses, AccountingError), mapping.py (pure: settings, what syncs, documents, tax match, idempotency key)
app/integrations/xero.py   XeroAdapter (OAuth, Connections, Accounts, TaxRates, Contacts, Invoices; 429/5xx retryable, 401/403 revoked)
app/services/accounting/
  connections.py  accounting_connections table: encrypted tokens, refresh when < 90 s left, settings, status
  setup.py        connect (signed state) / callback / settings / sync now / disconnect / sync log / retry
  sync.py         LedgerSync.run(): plan → push or void each record → AccountingSync row (≤ 20 per run)
  jobs.py         accounting_sync job, poller (ACCOUNTING_POLL_MINUTES)
  events.py       queue_sync(): one deduplicated job per organisation
```

- Triggers: `ApprovalService.approve` (+10 s), `ApprovalExecutor` after COMPLETED, "Sync now", sync turned on, poller.
- Routes under `/organizations/{id}/accounting` (GET, `/options`, `PUT /settings`, `POST /sync`, `DELETE`, `/records`, `/records/{id}/retry`); `/integrations/xero/connect` and `/callback`.
- One record's flow: save row PENDING → find or create contact → create document with `Idempotency-Key` → row SYNCED with Xero id and number. Retryable error: the job retries. Refusal: row FAILED, failures + 1. Revoked: connection ERROR. See D-033.
- Tests use `tests/fake_xero.py`, an in-memory Xero behind `httpx.MockTransport`.

## Reliability and security (Phase 11)

```text
app/core/middleware.py      BodySizeLimit, OriginCheck, RequestContext, SecurityHeaders
app/core/rate_limit.py      MemoryRateLimiter / RedisRateLimiter (sliding minute), RateLimit(rule, per_minute, by=user|ip) dependency
app/core/observability.py   log redaction, optional Sentry (D-035)
app/finance/consistency.py  pure cross-tab checks (references, totals)
app/services/maintenance/
  monitor.py       job summary per kind, failed jobs, "behind" when the oldest wait > 10 min
  backups.py       Drive copies, retention, restore (D-036)
  integrity.py     row + consistency check, latest report per organisation
  housekeeping.py  purge sessions, old jobs, idempotency keys
  scheduler.py     spreadsheet_backup and integrity_check jobs, MaintenancePoller (hourly tick)
  keys.py          re-encrypt every stored token with the newest key (`python -m app.cli reencrypt`)
```

- **Middleware order** (outermost first): CORS → SecurityHeaders → RequestContext → OriginCheck → BodySizeLimit. The body limit must stay innermost (see D-034).
- **Organisation guard:** `app/api/router.py` mounts every organisation-scoped router on one `APIRouter(dependencies=[OrganizationGuard])`. A new organisation route goes there, not on `api_router`. `tests/test_access_control.py` checks every route automatically.
- **Rate limits** are declared on the route: `dependencies=[RateLimit("copilot", per_minute=20, by="user")]`.
- **Routes** under `/organizations/{id}` (`routes/maintenance.py`): `GET /jobs`, `POST /jobs/{job_id}/retry`, `GET|POST /backups`, `POST /backups/{backup_id}/restore` (owner), `GET|POST /integrity`. Sessions: `GET /auth/sessions`, `DELETE /auth/sessions/{id}`, `POST /auth/sessions/sign-out-others`.
- **Tables** (migration 0007): `spreadsheet_backups`, `integrity_reports`; `user_sessions.last_seen_at`, `organizations.automatic_backups`; partial unique index `uq_jobs_active_dedupe_key`.
- Procedures for people on call: [operations.md](operations.md). Review: [security.md](security.md).

## Deployment and pilot (Phase 12)

```text
render.yaml                 one free Render web service (D-042)
deploy/render/
  Dockerfile                web build (Next standalone) + API venv in one image
  start.sh                  migrations → API on 127.0.0.1:8000 → Next.js on $PORT; stops if either stops
frontend/src/app/api/v1/[...path]/route.ts   forwards /api/v1/* to the API (D-041)
.github/workflows/ci.yml    tests (SQLite, Postgres), frontend checks, audit, image builds
app/services/pilot.py       FeedbackService, recent_feedback, usage_report (platform DB only)
app/api/routes/feedback.py  POST /organizations/{id}/feedback
```

- `APP_URL` (defaults to Render's `RENDER_EXTERNAL_URL` in the container) derives every public address.
- `REDIS_URL`, when set, switches rate limits to Redis and adds `redis` to the readiness checks (D-038).
- Migration 0008: `feedback` table, `users.last_seen_at` (written with the session touch, at most every 5 minutes).
- See D-039 (feedback), D-041 (forwarding), D-042 (hosting). Setup: [setup.md](setup.md).

## Invoice PDFs (D-043)

```text
app/finance/invoice_profile.py      InvoiceProfile (stored as JSON on the organisation), GST state codes
app/finance/invoice_document.py     pure: what the PDF says (amounts, words, place of supply, watermark)
app/services/finance/invoice_pdf.py reportlab layout only
```

- `GET /organizations/{id}/invoices/{iid}/pdf`; the frontend links to it (`financeApi.invoicePdfUrl`) as a full-page download.
- Migration 0009: `organizations.invoice_profile`.

## Drive folders (D-044)

```text
app/finance/drive_layout.py                 pure: which folder each document and invoice PDF belongs in
app/services/maintenance/drive_folders.py   the reconcile pass (folders, moves, PDFs)
app/services/maintenance/drive_events.py    queue_arrange: deduplicated, 20 s settle
```

- Queued after changes by `deps.arrange_drive_after_change` (router dependency), after document, approval, message and backup jobs (`runtime._then_arrange`), and hourly by the maintenance poller.

## Banking, part 1 (D-047)

```text
app/models/banking.py                  BankAccount, BankTransaction (tabs BankAccounts 120, BankTransactions 121)
app/finance/banking.py                 pure: balance, passbook (running balance), default account, account matching
app/services/finance/banking.py        BankingService + helpers for invoices and expenses (post, linked, mark_void)
app/api/routes/banking.py              /organizations/{id}/banking/...
frontend/src/app/(app)/banking/        accounts, passbook, new account, new entry (money in / out / transfer)
frontend/src/components/banking/       account select, transactions table, payment lines
```

- A transaction is a positive amount with a direction (IN / OUT). Kinds: RECEIPT (invoice payment), PAYMENT (expense paid), TRANSFER_IN / TRANSFER_OUT (two legs sharing a `transfer_id`), DEPOSIT, WITHDRAWAL. Balance = opening balance + in − out over POSTED lines; nothing is stored as a balance.
- Mistakes are voided, never deleted. Voiding a receipt lowers the invoice's amount paid; voiding an expense payment makes the expense unpaid; voiding one transfer leg voids both.
- Invoices: `record_payment` posts the receipt first and voids it if the invoice update fails. Expenses: `_settle` keeps the posted payment in step with the payment status and account (void and re-post on change).
- Banking is optional: with no accounts nothing is posted and payments behave as before. With accounts, a payment without an account goes to the default account.
- Older spreadsheets gain the two tabs on the first Drive-arrange pass after deploy (`SpreadsheetService.upgrade`, once per process per organisation). Until then read views show no banking data rather than failing.
- New tab ids must never reuse a retired one (`RETIRED_SHEET_IDS`, guarded by a test).
- Copilot: intent `record_payment` drafts a payment for an invoice (by number, or the customer's invoice whose balance matches); `bank_account` names the account ("into HDFC", "paid by cash"); topic `bank_balances` answers "what's our bank balance?".

## HR, part 1: employees and onboarding (D-048)

```text
app/models/employees.py                Employee (tab Employees 122); PRIVATE_FIELDS are masked in the audit log
app/hr/                                pure: rules (Aadhaar Verhoeff, PAN, mobile, PIN, codes), pins (scrypt),
                                       id_card (Pillow PNG), joining_letter (reportlab PDF), welcome_email,
                                       invite_email (the onboarding link, D-053),
                                       profile (policies, signatory), assets/ (Roboto, default policies)
app/services/hr/                       employees (manager actions), onboarding (the public form), welcome (job),
                                       files (Drive HR/<code> <name>/), access (link tokens), documents
app/api/routes/employees.py            /organizations/{id}/employees/..., /organizations/{id}/hr/settings
app/api/routes/join.py                 /join/{token}: public, rate limited by IP, multipart up to ~21 MB
frontend/src/app/(app)/people/         list, add (shows the link once), employee page, edit
frontend/src/app/join/[token]/         the employee's onboarding form (outside the signed-in app)
frontend/src/components/organization/hr-settings-panel.tsx   Settings → HR (policies, signatory)
```

- Flow: a manager adds name and role → an `Employees` row (INVITED) and an `employee_access` row with the SHA-256 of a random token (24 h) → the manager sends `/join/<token>` by hand → the employee submits → the token is claimed atomically (UPDATE … RETURNING), files go to Drive, the PIN hash is stored, the row becomes ACTIVE, the token hash is cleared → job `employee_welcome` renders the E-ID card and joining letter, stores both in Drive and emails them from the connected Gmail. Any failure before the row is ACTIVE releases the claim and removes the uploads, so the link can be used again.
- Secrets (token hash, PIN hash, failed attempts) live in the platform DB; the sheet never holds them. The full Aadhaar number is checked and dropped; only the last 4 digits are kept.
- Employee code `<PREFIX>-0001`: the prefix is unique across organisations (`organizations.employee_prefix`), so the code alone finds the organisation at the employee portal (H2).
- Policies: `organizations.hr_profile` or the bundled template. The form sends the version (SHA-256 prefix) it showed; a mismatch is a 409 and the employee reads the new text.
- Files are served to managers only, with `no-store`, `nosniff` and `frame-ancestors` limited to the app's origins. Photos are opened only as JPEG, PNG or WebP.
- Sending needs the `gmail.send` scope; without it the employee is still onboarded and the page shows why, with Resend.

## HR, part 2: employee portal and reimbursements (D-049)

```text
app/models/reimbursements.py           Reimbursement (tab Reimbursements 123), statuses, employee categories → expense categories
app/db/models.py                       EmployeeSession (employee_sessions); EmployeeAccess pin_reset_token_hash / expires_at
app/services/hr/portal.py              PortalAuth: sign in (code + PIN, lockout), identify, sign out, change PIN, reset PIN
app/services/hr/reimbursements.py      EmployeeClaims (submit, withdraw, own claims) and ReimbursementService (approve → expense, reject, pay)
app/services/hr/claim_notice.py        job reimbursement_notice: approved / not approved / paid email (app/hr/claim_email.py)
app/services/hr/mail.py                gmail_sender shared by the welcome and claim emails
app/api/routes/portal.py               /portal/...: session, me, pin, id-card, joining-letter, reimbursements, pin-reset/{token}
app/api/routes/reimbursements.py       /organizations/{id}/reimbursements/...: list, get, receipt, approve, reject, pay
frontend/src/app/portal/               sign-in and home, claims/new, pin, reset/[token] (outside the signed-in app)
frontend/src/components/portal/        the portal's components
frontend/src/app/(app)/reimbursements/ the manager's list and claim page
```

- Portal cookie `lp_portal` has `path=/api/v1/portal`: the browser sends it only to portal routes. `GET /portal/me` answers 401 when signed out; the page then shows sign-in.
- Flow: employee submits (receipt to Drive `HR/<code> <name>/`, row SUBMITTED) → manager approves → `ExpenseService.create` (idempotency key `reimbursement:<id>`) then the expense becomes APPROVED and the claim APPROVED → manager pays → `ExpenseService.set_payment_status(PAID, account)` → claim PAID. Each step queues `reimbursement_notice`.
- The status shown is derived: an APPROVED claim whose expense is paid reads PAID.
- Sidebar: `navigation.ts` gives each section a `group` (`finance` or `hr`) and `managersOnly`; the sidebar draws collapsible groups and keeps closed groups in `localStorage` (`lp.nav.closed`).

## HR, part 3: salary and offboarding (D-050)

```text
app/hr/letters.py                      the letterhead, styles and signature every HR letter shares
app/hr/joining_letter.py               + Annexure B: Salary when monthly_gross is set
app/hr/relieving_letter.py             the relieving letter (pure)
app/hr/relieving_email.py              the email that carries it (pure)
app/hr/exits.py                        exit dates: 18:00 on the last day, portal read-only after, closed after 90 days
app/services/hr/employees.py           record_exit, cancel_exit, resend_relieving, relieving_letter
app/services/hr/relieving.py           job employee_relieving: mark EXITED, file the letter, email it
frontend/src/components/hr/exit-panel.tsx   Offboard…, Leaving (change / cancel), Left (letter, resend)
```

- Flow: Offboard… → the exit fields on the Employees row (still ACTIVE: "leaving") → `employee_access.access_ends_at` = midnight after last day + 90 → job `employee_relieving` queued with `delay` until 18:00 local on the last day (dedupe key per day) → the job checks the day still matches, sets EXITED, files `Relieving letter <code>.pdf` in the employee's folder and emails it.
- Portal: `EmployeeClaims.working()` refuses new claims and withdrawals after the last working day; `PortalAuth` refuses sign-in and sessions after `access_ends_at`.

## HR, part 4: salary and TDS (D-051)

```text
app/payroll/tax_tables.py              dated rates per tax year (new regime)
app/payroll/tax.py                     the year's tax: slabs, rebate + marginal relief, surcharge + relief, cess
app/payroll/pay.py                     months, pro-rating, components, monthly TDS (pure)
app/models/payroll.py                  PayrollRun, Payslip, TdsMode (AUTO/CUSTOM/SKIP), TdsStatus (HELD/NIL/NOT_HELD)
app/hr/payslip.py, payslip_email.py    the payslip PDF and its email (pure)
app/services/hr/payroll.py             create / edit / refresh / approve / pay / challan / register / opening
app/services/hr/payslip_notice.py      job payslip_email: file the PDF in Drive, email it
app/api/routes/payroll.py              /organizations/{id}/payroll…; portal: /portal/payslips
frontend/src/app/(app)/payroll/        runs, run detail (payslip editor, approve, pay, challan), TDS register
```

- Flow: Start <month> → a payslip per employee on the rolls (`why_not_in` explains who is left out) → edit unpaid days, additions, TDS decision → Approve (two expenses) → Mark salaries paid (bank payment; `payslip_email` jobs queued before the run is saved) → Record challan (pays the TDS expense).
- "So far" for a month = approved runs earlier in the tax year + the employee's opening figures.

## Company memory (D-056, D-058)

```
as it comes  gmail_sync (received and sent) ─► index_mail ──┐
             Slack event, WhatsApp message ─► remember_chat ─┤
             process_document ─► on_read (DocumentMemory) ───┤
the past     memory_import, one small step per job ──────────┤  email, Slack, records in the Sheet
             POST /mail-memory/whatsapp (Export chat file) ──┤
                                                             ▼
             mail_messages (one item) · mail_chunks (its text in pieces) · mail_facts (kind, party, amount)
             ─► embed_memory: vectors (integrations/voyage.py), when VOYAGE_API_KEY is set

copilot, topic mail ─► copilot/mail.py ─► services/mail_memory/search.py
             amounts / kind ─► mail_facts filter
             otherwise      ─► words (full-text) + meaning (pgvector) ─► rank fusion
             no words       ─► the newest items of that person, place or period
             nothing found  ─► Gmail search by words (not stored)
```

- Pure parts, `app/mail_memory/`: pieces, search words, fusion, the query and result types, `estimate.py` (amounts by rules), `whatsapp_export.py` (the exported file).
- `services/mail_memory/`: `store.py` (tables; Postgres full-text and pgvector when present, LIKE and JSON vectors otherwise), `indexer.py` (email), `history.py` (past email), `slack.py`, `chats.py` (WhatsApp), `records.py` (documents and what the Sheet had before), `imports.py` (import state, steps, `MemoryPoller`), `search.py`.
- An item's key (`mail_messages.gmail_id`) is the Gmail id, `slack:<team>:<channel>:<ts>`, `whatsapp:<id>` or `doc:<document id>`, so storing twice does nothing.
- An import step enqueues the next one under its own dedupe key (`step`); the poller restarts an import whose job is gone.
- The Postgres-only column and indexes are listed in `db/models.MAIL_PG_EXTRAS`. With pgvector 0.8, filtered searches keep scanning until enough pieces match.
- API: `GET /organizations/{id}/mail-memory` (counts, imports), `POST …/import` and `POST …/whatsapp` (owners and admins), `DELETE` (owner: forget, and stop imports). Search goes through the copilot, which refuses it in a Slack channel (`private=False`).

## Errors

All error responses share one envelope:

```json
{ "error": { "code": "not_found", "message": "Invoice not found", "details": {}, "request_id": "…" } }
```

| Exception | Status | code |
|---|---|---|
| `NotFoundError` | 404 | `not_found` |
| `ConflictError` | 409 | `conflict` |
| `DomainValidationError` | 422 | `validation_failed` |
| request body/query invalid | 422 | `invalid_request` |
| `AuthenticationError` | 401 | `unauthenticated` |
| `PermissionDeniedError` | 403 | `forbidden` |
| `RateLimited` | 429 | `rate_limited` (with `Retry-After`) |
| request body too large | 413 | `payload_too_large` |
| `ExternalServiceError` | 502 | `external_service_error` |
| anything else | 500 | `internal_error` (details hidden, logged) |

## Logging

- `logging.getLogger(__name__)` in every module; structured context via `extra={...}`.
- Every line carries the request ID (from the `X-Request-ID` header, or generated). The ID is returned in the response header and in error bodies.
- `LOG_JSON=true` emits one JSON object per line (production). Otherwise human-readable.
- Never log tokens, secrets or full financial documents. As a safety net, every record passes through `RedactingFilter`, which masks token-like values (D-035).
- Errors go to Sentry when `SENTRY_DSN` is set (API and worker), without bodies, cookies, headers or user data.

## Health

- `GET /api/v1/health` — liveness: the process serves HTTP.
- `GET /api/v1/health/ready` — readiness: runs every check registered with `HealthService.register(name, check)`; 503 if any fails. Each integration registers its own check when it is added.
- `GET /api/v1/health/jobs` — background work: counts of waiting, running and recently failed jobs; 503 when the oldest waiting job is over 10 minutes late (worker down or overloaded). No organisation data.

## Frontend structure

- **Routes** (`src/app/`) compose components; they hold no reusable UI.
- **Sections** are defined once in `src/lib/navigation.ts`; the sidebar and `SectionPage` read from it. Adding a section = one entry there + one `page.tsx`.
- **UI primitives** (`components/ui/`) take props only. Data fetching lives in routes or `components/system/`.
- **Backend calls** go through `src/lib/api/client.ts` (`apiFetch`), one small module per resource (`auth.ts`, `organizations.ts`, `integrations.ts`, …). Errors arrive as `ApiError` with the backend envelope. OAuth starts are full-page navigations to `apiUrl(...)`, never `fetch`.
- **Session:** everything under `(app)/` is inside `SessionProvider`, which loads `/auth/me`, sends a 401 to `/login`, and sends users without an organisation to `/onboarding`. Components read it with `useSession()` / `useOrganization()`.
- **Data loading** in client views uses `useResource(fetcher, key)` (`src/lib/use-resource.ts`): `key` captures every input, and data from an old key is never shown. Search boxes go through `useDebounced`, because each request reads whole sheet tabs.
- **Dynamic routes** (`/invoices/[id]`) pass the `params` promise into `<Suspense>` (Cache Components rule); the `(app)` layout wraps `SessionProvider` in `<Suspense>` because it reads the pathname.
- **Route-only components** live in that route's `_components/` folder (the underscore keeps Next.js from treating it as a route). Move a component to `src/components/` once a second route needs it.
