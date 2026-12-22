# Progress

Status of every phase in [plan.md](plan.md). Legend: `[x]` done · `[~]` in progress · `[ ]` not started.

| # | Phase | Status |
|---|---|---|
| 1 | Project foundation and infrastructure | **Done** |
| 2 | Google authentication and organisations | **Done** |
| 3 | Google Sheets storage engine | **Done** |
| 4 | Core finance models and services | **Done** — awaiting owner's walkthrough |
| 5 | Document management and intelligence | **Done** — owner tested |
| 6 | AI finance copilot | **Done** — owner tested |
| 7 | Approval and workflow engine | **Done** — owner tested |
| 8 | Communication channel integrations | **Done** — owner tested |
| 9 | Dashboard and user experience | **Done** — owner tested |
| 10 | Accounting software integration | **Done** — owner tested |
| 11 | Testing, security and reliability | **Done** — owner tested |
| 12 | Deployment and initial launch | **Built** — waiting for a server, a domain and the first pilot customers |

**Milestone (plan §8): Google Sheets POC** — needs Phases 2–3 and the invoice slice of Phase 4.

---

## Phase 1 — Project foundation and infrastructure

**Repository and project setup**
- [x] Create the GitHub repository (pushed by the owner; CI passed)
- [x] Initialise the Next.js frontend (Next 16.5, React 19, TypeScript, Tailwind 4)
- [x] Initialise the FastAPI backend (Python 3.13, uv)
- [x] Docker and Docker Compose (multi-stage images, prod-like compose + dev override)
- [x] Environment-variable management (`backend/.env.example`, `frontend/.env.example`, pydantic-settings)
- [x] Development and production environments (`ENVIRONMENT`, compose targets `dev` / `prod`)
- [x] Logging and error-handling conventions (see [architecture.md](architecture.md))

**Backend foundation**
- [x] FastAPI app factory `create_app()` — `backend/app/main.py`
- [x] Versioned API routing under `/api/v1`
- [x] Pydantic request/response validation
- [x] Centralised exception handling with one error envelope
- [x] Health checks: `GET /api/v1/health` (liveness), `GET /api/v1/health/ready` (readiness)
- [x] CORS from configuration
- [x] Service and repository layers (`services/`, `storage/base.py` contract, in-memory implementation)
- [x] Request IDs on every request and log line
- [x] Tests: 10 passing (health, errors, repository contract)

**Frontend foundation**
- [x] Next.js with TypeScript
- [x] Tailwind CSS with design tokens (black / orange, square corners; typeface now Roboto, D-017)
- [x] Application layout (sidebar shell, responsive)
- [x] Navigation structure for all 8 sections (plan §9), driven by `src/lib/navigation.ts`
- [x] Authentication page (`/login`, Google button disabled until Phase 2)
- [x] Reusable UI components: Button, ButtonLink, Panel, Badge, Stat, PageHeader, EmptyState
- [x] Typed API client with the backend error shape; live API status indicator

**Open items carried forward**
- [x] Build and run both Docker images (Phase 12: both built; full stack run with Caddy)
- [x] `git init`, first commit and push (Phase 12)
- [x] CI (lint, typecheck, tests on SQLite and Postgres, audit, image build): `.github/workflows/ci.yml`, runs once pushed

---

## Phase 2 — Google authentication and organisations

**Google Cloud**
- [x] Project, Sheets + Drive APIs, consent screen, web client, redirect URI, test users ([setup/google-cloud.md](setup/google-cloud.md)) — done by owner
- [x] Credentials in `backend/.env`

**Backend**
- [x] Platform database: SQLAlchemy models, Alembic migration `0001`, SQLite (dev) / Postgres (Docker, prod) — D-009
- [x] Google OAuth client: authorization URL, code exchange, ID-token verification (signature, audience, issuer, expiry), revoke
- [x] Sign-in flow with PKCE and signed state cookie; open-redirect protection — D-011
- [x] Server-side sessions, HTTP-only cookie, `/auth/me`, `/auth/logout` — D-010
- [x] Incremental `drive.file` grant with offline access; same-account and scope checks
- [x] Encrypted refresh-token storage (Fernet, rotatable keys); disconnect revokes at Google
- [x] Organisations: create, list, get, update (version-checked), members; roles OWNER / ADMIN / MEMBER — D-012
- [x] Origin check on state-changing requests (CSRF defence in depth)
- [x] Database readiness check; `migrate` job + Postgres in compose
- [x] Tests written: auth flow, integrations, organisations, security, Google client, migrations-match-models
- [x] Dependencies installed; 50 backend tests pass; ruff clean
- [x] `SECRET_KEY` / `TOKEN_ENCRYPTION_KEYS` generated into `backend/.env`; local database migrated
- [x] Smoke test on real config: Google accepts the authorization request (client ID + redirect URI valid)
- [x] Manual end-to-end check with the real Google account — confirmed by owner

**Frontend**
- [x] Login with Google, error messages for every callback failure, skip if already signed in
- [x] Route protection: `proxy.ts` (cookie present) + `SessionProvider` (backend-validated)
- [x] Onboarding: create organisation → connect Google Drive
- [x] Settings: edit organisation (role-aware, conflict handling), account, team list
- [x] Integrations: Google Drive status, connect, disconnect
- [x] Overview checklist reflects real setup state
- [x] Typecheck, lint, production build clean

**Deferred (with reason)**
- Inviting teammates → done in Phase 7 (D-028).
- Switching between several organisations → UI uses the first membership; the API already supports many.

## Phase 3 — Google Sheets storage engine

**Backend**
- [x] Google REST client: retries with backoff and `Retry-After`, token re-mint on 401, revoked grants detected and cleared — D-016
- [x] Drive: per-organisation folder + spreadsheet with `drive.file`
- [x] Sheet schema: 14 entity tabs + hidden `_Meta`; common columns (id, organization_id, version, status, source, external_id, created_at, updated_at, row_hash)
- [x] Create-or-repair provisioning from one pure plan; headers frozen, warning-protected; blocking problems reported, never auto-fixed — D-015
- [x] `SheetsRepository[T]`: header-name mapping, exact text values, optimistic versions, idempotency keys, find-before-retry appends — D-014, D-016
- [x] Per-organisation write lock (Postgres advisory / local) — D-013
- [x] Audit-log appends (best-effort, logged on failure)
- [x] Manual-edit detection (`row_hash`) and integrity check endpoint
- [x] API: spreadsheet status, create/repair, integrity check; migration `0002` (idempotency keys)
- [x] Tests: 87 pass (in-memory fake Sheets/Drive with fault injection); ruff clean

**Frontend**
- [x] Integrations: Spreadsheet panel (state, fixable/blocking issues, create/repair, open in Sheets, folder link, integrity results, reconnect when access expired)
- [x] Onboarding step 3: create spreadsheet
- [x] Overview checklist: "Create your finance spreadsheet"
- [x] Typeface switched to Roboto — D-017
- [x] Typecheck, lint, production build clean

**Open**
- [x] Owner creates the real spreadsheet from Integrations — confirmed by owner
- [x] Postgres advisory-lock path exercised (Phase 12: the whole suite runs on Postgres)

## Phase 4 — Core finance data models and services

**Rules (`backend/app/finance/`, pure)**
- [x] Decimal money: per-line half-up rounding to ISO 4217 minor units; totals are sums of lines — D-019
- [x] Currency validation (156 ISO codes) — also applied to organisation currency
- [x] Lifecycles: invoice and expense statuses, transitions, manager-only actions; OVERDUE derived — D-020
- [x] Customer/vendor matching by tax ID, email, normalised name — D-021
- [x] Invoice numbering (INV-00001…), unique numbers; fixed expense categories

**Services and API**
- [x] Customers and vendors: create, update, archive/restore, search, match, details, transaction history
- [x] Invoices: create/edit drafts with lines, numbering, due dates from payment terms, currency defaults, tax, lifecycle actions, payments, customer history
- [x] Expenses: create/edit drafts with lines, categories, vendor, bill number, payment status, lifecycle, vendor history
- [x] Duplicate detection (contacts, expenses) with explicit override; idempotent creates
- [x] Line sets: atomic-looking header + lines writes on Sheets — D-018; `create_many` / `delete_many` in storage
- [x] Overview summary per currency; reference data endpoint
- [x] Schema v2 (line_set_id, Expenses.reference); row hash made column-addition safe — D-022
- [x] Tests: 130 backend tests pass (rules, services in memory, API against fake Sheets with faults); ruff clean

**Frontend**
- [x] Contacts: customers/vendors tabs, search, archived toggle, create, detail with edit, archive, totals, history
- [x] Invoices: list with status filters and search, create, edit draft, detail with actions and payments
- [x] Expenses: list with status/category filters and search, create, edit draft, detail with actions and payment status
- [x] Live line totals computed exactly (BigInt) with the server's rounding
- [x] Duplicate warnings with "save anyway"; storage errors point to Integrations
- [x] Overview figures from the summary; checklist ticks customers and invoices from real data
- [x] Typecheck, lint, production build clean (22 routes)

**Open**
- [ ] Owner repairs the spreadsheet once (schema v2 adds columns) and walks through customer → invoice → payment, expense
- [ ] Signed-in screens not screenshotted (needs the owner's session)
- [ ] Sheets read quota: every list reads whole tabs with the owner's grant; add a short-lived read cache if limits are hit (Phase 11 kept it open: no limit hit in tests; see production-readiness.md)
- [ ] Pagination: lists return everything (fine at Sheets scale; revisit with the Postgres move)

**Deferred (with reason)**
- Receipt upload and linking → Phase 5 (Documents). `document_id` exists on expenses.
- Approval workflow with version pinning → done in Phase 7 (D-027).
- PDF invoices and emailing → later phase; "mark as sent" records that it was sent.

## Phase 5 — Document management and intelligence

**Upload and storage**
- [x] Upload API (multipart): PDF, JPEG, PNG checked by content; size limits; safe file names
- [x] Duplicate files refused by SHA-256 (with a link to the original)
- [x] Files stored in the organisation's Drive folder, tagged for safe retry — D-025
- [x] Documents tab: metadata, classification, processing status, extraction, linked record (schema v3)
- [x] Original served back through the API for preview (PDF inline, images)

**Pipeline (validation → Drive → OCR/classification/extraction → validation → proposal)**
- [x] Background jobs: durable queue in the platform DB, leases, retries with backoff, dedupe — D-023
- [x] Worker in-process by default, or `python -m app.worker`; `worker` service in docker-compose
- [x] Claude reads PDFs and photos: classification + extraction to a fixed JSON schema — D-024
- [x] Validation engine: required fields, numbers, dates, subtotal + tax = total, lines vs total, vendor/customer identity (exact and similar), duplicate expenses, existing invoice numbers, payment → invoice, AI-uncertain fields flagged
- [x] Proposals: expense (bill/receipt), invoice (sales invoice), payment (against a matched invoice)

**Association**
- [x] Create expense/invoice from a document (`document_id`) links both ways; repaired on read if the back-link was lost
- [x] Attach to an existing expense or invoice; archive/restore; read again

**Frontend**
- [x] Documents section: drag-and-drop upload, filters (all / needs attention / archived), search, live status while reading
- [x] Document page: original preview, next step, checks, what the document says (flagged fields marked), attach to existing
- [x] Expense and invoice forms pre-filled from a document (`?document=`); record pages link to their source document

**Verified**
- [x] 173 backend tests (rules, queue, API end to end with fake Drive/Sheets/AI incl. lost upload response); ruff clean
- [x] Frontend typecheck, lint, production build (24 routes)

**Open**
- [ ] Owner adds `ANTHROPIC_API_KEY` to `backend/.env`, repairs the spreadsheet (schema v3), restarts the backend, uploads a real bill
- [ ] No real Claude call made yet (no key in this environment); prompt quality on real documents unmeasured
- [ ] Payment confirmations: the proposal points to the invoice; recording the payment is still manual on the invoice page
- [ ] Credit notes are classified and checked but propose nothing yet

## Phase 6 — AI finance copilot

**Understanding (plan §6.1–6.2)**
- [x] Intent classification: create invoice, record expense, register customer/vendor, update invoice, find records, financial question, unclear (asks back)
- [x] Entity extraction: customer, vendor, amount, currency, invoice number, dates, due date / "due in N days", tax rate and tax-inclusive amounts, line items, description, payment terms, category, paid/unpaid
- [x] One Claude call with structured outputs (fixed JSON schema), conversation context (last 10 turns), today's date and time zone — D-026

**Instruction → proposal (plan §6.3–6.4)**
- [x] Backend resolves the customer/vendor (exact, then similar name, never archived); an unknown name becomes "add first"
- [x] Calculates lines and totals with the finance rules; tax-inclusive amounts split; currency from instruction → contact → base
- [x] Validates: missing customer or amount, unreadable numbers and dates, unknown currency, due before issue, negative amounts, duplicate contacts, updates only on draft invoices
- [x] The draft is the finance API's request body; confirmed by a person through the normal endpoints (idempotent, duplicate warnings, audit). The copilot itself has no write path.

**Financial Q&A (plan §6.5)**
- [x] Read-only queries over the books: overdue invoices, outstanding invoices, customer balances, owed to vendors, expenses (period, vendor, category), revenue invoiced (period), invoice lookup (customer, number, status, period), overview
- [x] Totals per currency (never added across currencies); rows link to the records
- [x] Answer phrased by Claude from the computed findings only; deterministic reply for empty results, lookups and when the model is unavailable

**Frontend**
- [x] Copilot section: conversation, example prompts, draft cards (facts, lines, totals, decisions, problems, confirm, new-contact-first), result tables with figures
- [x] `/copilot` protected by the proxy

**Verified**
- [x] 219 backend tests (46 new: 28 copilot rules incl. the plan's example, 10 API end to end with a fake model, where every draft is accepted by the real finance API, and 8 adapter tests against a fake HTTP transport); ruff clean
- [x] Frontend typecheck, lint, production build (25 routes)

**Open**
- [ ] Owner's walkthrough with real instructions; prompt quality on real phrasing not measured yet
- [ ] Conversations are not stored (browser tab only); persisting them belongs with the Inbox (Phase 8)
- [ ] Drafts can't yet be opened in the full form for editing before saving; saved drafts are edited on the record page
- [ ] Recording a payment by instruction ("ABC paid INV-00012") is not an intent yet

## Phase 7 — Approval and workflow engine

**Workflow lifecycle (plan §7.1)**
- [x] State machine RECEIVED → PROCESSING → PROPOSED → PENDING_APPROVAL → APPROVED / REJECTED → EXECUTING → COMPLETED / EXECUTION_FAILED, plus WITHDRAWN and SUPERSEDED; every step checked in one place and kept in the request's history — D-027
- [x] Approval requests stored in the Approvals tab (schema v4); every write also in AuditLog
- [x] Submit and approve are workflow-only; record pages' Submit / Approve go through it

**Approval interface (plan §7.2)**
- [x] Approvals list: waiting, not applied, decided, all
- [x] Review page: proposed operation, transaction details, source document with confidence (AI-unsure fields, differences from the document), checks, missing information, request facts, history
- [x] Approve, Reject (reason required), Edit (withdraw and open the edit form), Withdraw, Retry
- [x] Record pages show their latest request; copilot drafts can be submitted for approval right after saving

**Approval rules (plan §7.3)**
- [x] Organisation policy: owner only or owner and admins; self-approval allowed or a second person required; owner-only changes — D-028
- [x] Authorised-user checks on every decision; members never approve
- [x] Approval history, rejection reasons, timestamps (submitted, decided, applied)
- [x] Version pinning plus a content fingerprint (catches direct spreadsheet edits); a changed record supersedes its requests, including completed ones after a return to draft
- [x] Team: invite by email (accepted at sign-in), change roles, remove members, leave

**Execution safety (plan §7.4)**
- [x] Idempotency key per submitted record version; a repeated submit finishes the first
- [x] Duplicate execution prevented: pinned version check, "already applied" detection
- [x] Execution lock: the organisation's write lock held for the whole run; abandoned runs are resumed
- [x] Retries: delayed backup job with backoff, plus manual retry; failure states with the reason
- [x] Audit events for every request and record write
- [ ] Payment execution — outside the MVP (plan §7.4)

**Verified**
- [x] 257 backend tests (38 new: 17 rules, 12 service incl. failure injection and a simulated crash, 5 API incl. the backup job after a Sheets outage, 4 team); ruff clean
- [x] Frontend typecheck, lint, production build (26 routes)
- [x] Local database migrated to 0004; servers restarted; smoke test

**Open**
- [ ] Owner repairs the spreadsheet once (schema v4), then walks through submit → approve, and invites a second person
- [ ] Invitees must be Google OAuth test users while the consent screen is in testing
- [ ] No notification when something is waiting (email/Slack arrive with Phase 8); no pending count in the sidebar yet (Phase 9)
- [ ] RECEIVED / PROCESSING / PROPOSED are used once channels create proposals (Phase 8)

## Phase 8 — Communication channel integrations

**Unified message model and pipeline (plan §8.4)**
- [x] One `Message` record for every channel (Messages tab, schema v5): channel, sender, sender kind, member, subject, content, attachments, received time, status, intent, summary, reply, draft — D-030
- [x] One `process_message` job for all channels, deduplicated on the channel's message id; webhooks only queue
- [x] Attachments filed through the normal document upload (`source` = channel, `Documents.message_id`), then read by the document job
- [x] A member's text read by the copilot: drafts wait in the Inbox, questions are answered in the chat; anyone else can only send documents
- [x] Inbox: Needs you / All / Ignored; message page with the copilot's draft card, Dismiss, Process again

**Gmail (plan §8.1)**
- [x] Connect: read-only Gmail grant added to Drive's, by an owner or admin — D-029
- [x] Retrieval via history ids every 5 minutes and on "Check now"; first check looks back two days
- [x] Metadata, attachments, sender identification (member by email), thread id, processing status
- [x] Relevance: document attachments, member senders, finance words in the subject; the rest never stored

**Slack (plan §8.2)**
- [x] OAuth v2 install, workspace connection, bot token encrypted
- [x] Events (DMs, mentions) with signature check; file download; users matched to members by email
- [x] Approval notifications as DMs with Approve / Reject (reason dialog); message updated after the decision — D-031

**WhatsApp Business Platform (plan §8.3)**
- [x] Business number connected with a system-user token (checked with Meta); members link their own numbers
- [x] Webhook verification and signature check; text, documents and photos; media download
- [x] Approval notices: buttons in the 24-hour window, approved template outside it; button replies decide
- [x] Delivery statuses recorded

**Verified**
- [x] 278 backend tests (21 new: 11 rules/payloads/signatures, 10 end to end with signed webhooks and fake Slack, Meta and Gmail); ruff clean; migrations match models
- [x] Frontend typecheck, lint, production build (28 routes)
- [x] Local database migrated to 0005; servers restarted; smoke test (webhooks refuse while unconfigured)

**Open**
- [ ] Owner: Repair the spreadsheet once (schema v5)
- [ ] Owner: follow docs/setup/gmail.md, slack.md, whatsapp.md; Slack and WhatsApp need a public HTTPS address (tunnel locally)
- [ ] Not yet tried against the real Slack, Meta and Gmail APIs (fakes only so far)
- [ ] Gmail's restricted scope needs Google verification before other companies connect mailboxes (Phase 12)
- [ ] WhatsApp numbers are linked without a confirmation code
- [ ] No email notifications (Gmail is read-only)

## Phase 9 — Dashboard and user experience

**Overview (plan §9.1)**
- [x] Invoiced revenue (approved, sent and paid invoices) with the amount collected; outstanding with overdue; expenses this month with unpaid bills; pending approvals
- [x] Other currencies in a table, never converted
- [x] "Waiting for you": approval requests, messages and documents to review, each linking to its queue
- [x] Recent activity from the records themselves (invoices, expenses, approval steps, documents, messages); members see only their own messages — D-032
- [x] One request (`/finance/overview`) reads each tab once, concurrently; the setup checklist hides once everything is done

**Financial Inbox (plan §9.2)**
- [x] "Needs you" lists messages to confirm and uploaded documents to review together; channel, status and the proposed draft per message (Phase 8)

**Invoices, expenses, contacts (plan §9.3–9.4, §9.6)**
- [x] Invoices: list, creation, details, customer, status, due dates (Phase 4)
- [x] Expenses: receipt column in the list; the receipt shown inline (PDF or image) on the expense page
- [x] Customers and vendors: directories, contact details, transactions and totals (Phase 4)

**Approvals (plan §9.5)**
- [x] Filters: Waiting, Approved, Rejected, Not applied, History; decided requests show when and by whom

**Integrations and settings (plan §9.7–9.8)**
- [x] Google account, spreadsheet, Gmail, Slack, WhatsApp; QuickBooks and Xero listed as coming soon (Phase 10)
- [x] Settings: organisation details, base currency (explained: never converted), team, approval rules, and a permissions table by role

**Navigation**
- [x] Sidebar counts for Approvals and Inbox (refreshed on navigation at most every 20 s, on focus and every 2 min)
- [x] "Arrives in Phase N" placeholders removed; every section has content

**Verified**
- [x] 280 backend tests (2 new: overview end to end through fake Sheets; attention and activity visibility for members); ruff clean
- [x] Frontend typecheck, lint, production build

**Open**
- [x] Owner: walked through and tested
- [ ] Counts refresh on a timer, not instantly after an action elsewhere
- [ ] Activity is derived from current records: an edit shows as "Updated", not what changed (the AuditLog tab has the detail)

## Phase 10 — Accounting software integration

**Adapter and provider (plan §10.2–10.3)**
- [x] Provider-neutral adapter protocol and pure mapping (`app/accounting/`) — D-033
- [x] Xero first (QuickBooks Online is closed in India); QuickBooks and TallyPrime shown as "Later"
- [x] Xero authorisation (OAuth, signed state, refresh token rotated and stored encrypted in the DB, never in the sheet)

**Sync (plan §10.3)**
- [x] Customers and vendors found by exact name or created; expenses without a vendor use "Unspecified vendor (LedgerPilot)"
- [x] Approved / sent / paid invoices → Xero sales invoices; approved expenses → bills; drafts by default
- [x] Cancelled records voided (or deleted if draft); paid ones refused with a message
- [x] Tax rates matched by percentage; account per expense category
- [x] Sync off until a manager turns it on; only records dated from `sync_from`

**External IDs, status, recovery (plan §10.3–10.4)**
- [x] AccountingSync tab (schema v6): Xero id and number, status, attempts, failures, history
- [x] Idempotency keys: a lost answer never creates a duplicate
- [x] Outages and rate limits retried with backoff; revoked access marks the connection "Needs attention"
- [x] Refusals retried 3 times, then Retry in the sync log
- [x] Triggers: after approval, after an applied approval, Sync now, every 15 minutes; 20 records per run

**Frontend**
- [x] Integrations → Accounting software (connect, settings, sync now, disconnect) and Sync log
- [x] Invoice and expense pages show whether and where the record was sent

**Verified**
- [x] 287 backend tests (7 new: tax matching, defaults and keys, connect and permissions, approved records reach Xero once, lost answers don't duplicate and refusals wait, outages retry and revoked access stops, disconnect); ruff clean; `alembic check` clean
- [x] Frontend typecheck, lint, production build; local DB at 0006

**Open**
- [x] Owner: tested
- [ ] Not yet tried against the real Xero API (fake only); granular scope names unverified (`XERO_SCOPES`)
- [ ] Not synced: payments, credit notes, attachments, contact updates; edits after sending are not resent
- [ ] TallyPrime connector agent (later)

## Phase 11 — Testing, security and reliability

**Testing (plan §11.1)** — map of every case to its tests: [testing.md](testing.md)
- [x] Functional tests for every area in the plan (auth, organisations, provisioning, CRUD, upload, extraction with a fake reader, validation, approvals, messages, accounting)
- [x] Concurrency tests on the real app: simultaneous invoices, one idempotency key, competing edits, repeated approvals, duplicate uploads, duplicate webhooks, concurrent enqueues, competing workers
- [x] Access test generated from the OpenAPI schema: every route refuses no session and other organisations

**Security (plan §11.2)** — review: [security.md](security.md)
- [x] Organisation guard on every organisation route, before the body is read — D-034
- [x] Gmail connect checks the role before going to Google
- [x] Request size limits (413) and per-instance rate limits (429)
- [x] Security headers on the API and the frontend (CSP, frame denial, nosniff, HSTS in production)
- [x] Idle session timeout; signed-in devices with sign-out of one or all others
- [x] Key rotation: `python -m app.cli reencrypt`
- [x] Log redaction; optional Sentry without personal data — D-035

**Reliability (plan §11.3)** — runbook: [operations.md](operations.md)
- [x] Weekly spreadsheet backups (8 kept), backup now, xlsx download, owner-only restore that keeps the current sheet and pauses accounting — D-036
- [x] Daily spreadsheet check (rows, references, totals) with Check now — D-037
- [x] Background work in Settings (waiting, running, failed, Retry) and `/health/jobs`
- [x] Duplicate active jobs prevented by the database (partial unique index); migration 0007
- [x] Daily housekeeping (sessions, old jobs, idempotency keys)
- [x] Failed jobs logged at ERROR; screen and global error pages in the frontend
- [x] Production-readiness checklist and Sheets limits: [production-readiness.md](production-readiness.md)

**Verified**
- [x] 318 backend tests (31 new: concurrency 6, access control 3, maintenance 10, jobs 2, health 2, auth 3, security 5); ruff clean; `alembic check` clean; local DB at 0007
- [x] Frontend typecheck, lint, production build; API and frontend headers checked on the running servers

**Open**
- [x] Owner: tested
- [x] Rate limits are per instance → shared through Redis (Phase 12)
- [ ] Frontend has no unit or browser tests yet
- [x] Dependency audit clean (Phase 12), and in CI
- [ ] Frontend CSP still allows `'unsafe-inline'` scripts (Next.js inline runtime)
- [ ] Sentry not tried with a real DSN
- [x] Postgres path: the full suite passes on Postgres 17 (Phase 12)

## Phase 12 — Deployment and initial launch

**Deployment (plan §12)** — guide: [deployment.md](deployment.md), D-038
- [x] Containerise frontend and backend (images built and run; non-root; health checks)
- [x] Production environment: `deploy/compose.yml`, `deploy/.env.example`, `deploy/backend.env.example` (addresses derived from one `DOMAIN`)
- [x] HTTPS: Caddy with automatic Let's Encrypt, HTTP redirected, only Caddy published
- [x] Background workers: a separate worker service, scalable
- [x] Redis: shared rate limits (atomic sliding window, fails open), in the readiness check
- [x] Logging and monitoring: JSON logs rotated, Sentry, uptime endpoints, `docker compose logs`
- [x] Database backups: nightly dumps (14 kept), one before each migration, restore script
- [x] `deploy.sh`: build → back up → migrate → start → wait for readiness; rollback documented
- [x] CI workflow (SQLite and Postgres tests, frontend checks, audit, images)
- [x] Line endings normalised to LF, plus `.gitattributes`; local git repository and first commit
- [ ] Domain and DNS (owner: no domain yet)
- [ ] Production Google OAuth client and published consent screen (owner)
- [ ] Server, `./deploy.sh`, uptime monitor, off-server dump copies, test restore (owner)

**Hosting free with no card (owner's card was declined)** — guide: [deployment-render.md](deployment-render.md), D-042 (replaces D-040/D-041 hosting)
- [x] `deploy/render/Dockerfile` + `start.sh`: Next.js and the API in one container; migrations at start
- [x] `render.yaml`: one free web service in Frankfurt, next to the Supabase database in Ireland, deploys after CI
- [x] The app forwards `/api/v1/*` to the API on localhost; `APP_URL` from `RENDER_EXTERNAL_URL`
- [x] Supabase session pooler as the database (free, always on); hosted URL parameters handled
- [x] Tested locally in production mode (health, sign-in redirect, origin check, 200 MB, clean shutdown); CI builds the image
- [ ] Owner: Supabase project, Render Blueprint, Google redirect URI, cron-job.org ping

**Pilot (plan §12)** — plan: [launch.md](launch.md)
- [x] Launch criteria mapped to evidence (all built)
- [x] In-app feedback ("Send feedback": Problem, AI got it wrong, Idea, Other) — D-039
- [x] Operator commands: `app.cli feedback`, `app.cli pilot-report`
- [x] Onboarding script, what to validate, rhythm and MVP release criteria
- [ ] First pilot customers onboarded
- [ ] Feedback collected and acted on; MVP release

**Verified**
- [x] 323 backend tests on SQLite and on Postgres 17 (5 new: Redis limiter, shared limits and failing open, hashed rate-limit keys, feedback, outsiders refused); empty env values become unset; ruff clean; `alembic check` clean; local DB at 0008
- [x] Postgres run found and fixed a migration that only worked on SQLite (`server_default=1` on a boolean)
- [x] The production stack ran on this machine (`DOMAIN=localhost`): HTTPS, readiness with Postgres and Redis, rate limit 429 after 20 sign-ins through Redis, a dump made and restored with the script, no `Server` header
- [x] `pip-audit` and `npm audit --omit=dev`: no known vulnerabilities
- [x] Frontend typecheck, lint, production build

**Open**
- [ ] Owner: buy a domain, create a server, production Google client; then [deployment.md](deployment.md)
- [x] Pushed to GitHub; CI passed on the first commit
- [ ] Gmail for customers needs Google's restricted-scope verification (CASA)
- [ ] One server is a single point of failure (recovery procedure in operations.md)
