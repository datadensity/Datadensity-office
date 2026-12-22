# Decision log

Short records of choices that shape the codebase. Newest last. Never delete an entry: if a decision is reversed, add a new one that supersedes it.

Format: **context** (why a choice was needed) · **decision** · **alternatives** · **consequences**.

---

### D-001 · Monorepo with `backend/` and `frontend/` — 2026-12-17

- **Context:** Two deployables that change together (API contract, error shape).
- **Decision:** One repository, one folder per deployable, each self-contained (own dependencies, Dockerfile, `.env.example`). Shared docs in `docs/`. Compose files at the root.
- **Alternatives:** Separate repos (harder to keep the contract in sync); a JS-style workspace tool (no benefit with one Python and one Node project).
- **Consequences:** Each folder can be built and deployed independently. No code is shared across the two folders.

### D-002 · `uv` for Python dependencies — 2026-12-17

- **Context:** Need reproducible installs locally and in Docker.
- **Decision:** `pyproject.toml` + committed `uv.lock`. Dev tools in a `dev` dependency group.
- **Alternatives:** pip + requirements.txt (no lock of transitive deps); Poetry (slower, heavier).
- **Consequences:** `uv sync --frozen` in Docker guarantees the locked set.

### D-003 · Next.js 16.5 with Cache Components and standalone output — 2026-12-17

- **Context:** The scaffold ships with `cacheComponents` and `partialPrefetching` enabled; this is the direction of the framework.
- **Decision:** Keep both on. Add `output: "standalone"` for small production images.
- **Consequences:** Data fetching is dynamic by default; cache explicitly with `use cache` when needed. Read `frontend/node_modules/next/dist/docs/` before using unfamiliar Next APIs (this version differs from older ones).

### D-004 · Repository protocol with optimistic versioning — 2026-12-17

- **Context:** Plan §3 requires a replaceable storage layer; plan §3.6 and §7.3 require version checks.
- **Decision:** `storage/base.py` defines a `Repository[T]` protocol. Every record has `id` (UUID), `organization_id`, timestamps and an integer `version`. `update()` requires `expected_version` and raises `ConflictError` on mismatch. An in-memory implementation is the reference used in tests.
- **Alternatives:** Last-write-wins (unsafe for approvals); row-number identity (forbidden by plan §3.3).
- **Consequences:** The Sheets repository (Phase 3) must implement the same contract and pass the same tests.

### D-005 · Services raise domain errors; the API layer maps them — 2026-12-17

- **Decision:** Services raise `AppError` subclasses (`NotFoundError`, `ConflictError`, …), never `HTTPException`. One set of handlers turns them into `{"error": {code, message, details, request_id}}`. Unexpected errors return a generic 500 and are logged with the request ID.
- **Consequences:** Services are usable from workers (Celery) where HTTP does not exist. The frontend handles one error shape (`ApiError` in `src/lib/api/client.ts`).

### D-006 · Redis and Celery deferred until first needed — 2026-12-17

- **Context:** The plan lists both. Nothing in Phase 1–2 uses them.
- **Decision:** Not added to compose yet. Add in Phase 3 (serialised writes per organisation, retries).
- **Consequences:** Fewer moving parts until they earn their place.

### D-007 · Browser calls the API directly (CORS) — revisit in Phase 2 — 2026-12-17 · *superseded by D-010*

- **Context:** Sessions in Phase 2 will likely use HTTP-only cookies. Cookies are simplest when frontend and API share a site.
- **Decision (provisional):** For now the browser calls `NEXT_PUBLIC_API_URL` directly with CORS + credentials. In Phase 2, choose between (a) serving the API under the same domain via a reverse proxy at `/api`, or (b) a Next.js route-handler proxy.
- **Consequences:** `NEXT_PUBLIC_API_URL` is baked in at build time; production images are built per environment.

### D-008 · Visual language — 2026-12-17 · *typeface superseded by D-017*

- **Decision:** Black-dominant dark theme, single orange accent (`#ff6a00`), Special Elite typeface everywhere, square corners (Tailwind radius scale removed), 1px hairline borders, no shadows or gradients. Details in [design-system.md](design-system.md).

### D-009 · A platform database alongside Google Sheets — 2026-12-17

- **Context:** Each organisation's business records live in its own spreadsheet (plan §2). But something must record who the users are, which spreadsheet belongs to which organisation, login sessions, and encrypted OAuth tokens — and the plan forbids tokens in Sheets. A spreadsheet cannot be its own index.
- **Decision:** A small SQL database for *platform* data only: `users`, `user_sessions`, `google_credentials`, `organizations`, `memberships`. SQLAlchemy 2 (async) + Alembic migrations. SQLite for local development, Postgres in Docker and production. Business records (invoices, expenses, …) still go to Sheets from Phase 3.
- **Alternatives:** A "master" spreadsheet (no constraints, no encryption story, slow); an external auth provider (adds a vendor, still needs tenant → spreadsheet mapping).
- **Consequences:** One more service in production (managed Postgres). It also gives Phase 3 a natural home for idempotency keys and per-organisation write locks, and makes the eventual Sheets → Postgres move (plan §11) incremental. Platform services use SQLAlchemy directly; the `Repository[T]` protocol remains the seam for business records.

### D-010 · Server-side sessions in an HTTP-only cookie (resolves D-007) — 2026-12-17

- **Decision:** After Google sign-in the backend creates a session row and sets `lp_session` (random token; only its SHA-256 is stored), `HttpOnly`, `SameSite=Lax`, `Secure` in production, 14-day expiry. The browser calls the API directly with `credentials: "include"`. Frontend and API must be **same-site** (e.g. `app.example.com` + `api.example.com`, with `COOKIE_DOMAIN=.example.com`); `localhost:3000` + `localhost:8000` already are.
- **Alternatives:** JWTs in localStorage (readable by any injected script, cannot be revoked); a Next.js proxy for all API calls (extra hop, more code).
- **Consequences:** Sign-out and revocation are immediate. CSRF is handled by `SameSite=Lax` plus an Origin check on state-changing requests (`OriginCheckMiddleware`). The frontend's `proxy.ts` only checks the cookie *exists* (to avoid flashing protected pages); the backend decides validity.

### D-011 · Backend-driven OAuth with PKCE; sign-in and Drive access are separate grants — 2026-12-17

- **Decision:** The backend runs the authorization-code flow (with PKCE) and owns the redirect URI. Sign-in asks only `openid email profile`. Drive access (`drive.file`, offline, `prompt=consent`) is a second, incremental grant started from onboarding or Integrations. Flow state (purpose, return path, PKCE verifier) travels in a signed 10-minute cookie scoped to `/api/v1/auth/google`; the `state` parameter must match it. The connect flow must return the *same* Google account as the signed-in user, and the user must tick the Drive permission (Google's consent screen lets them untick it).
- **Consequences:** Refresh tokens are encrypted with Fernet (`TOKEN_ENCRYPTION_KEYS`, rotation by prepending a key) and stored per user. Phase 3 uses the organisation **owner's** grant to provision and write the spreadsheet.

### D-012 · Organisation access returns 404 to non-members; roles OWNER / ADMIN / MEMBER — 2026-12-17

- **Decision:** All organisation routes are under `/organizations/{id}`, and every access goes through `OrganizationService.get_membership`, which returns 404 for non-members (IDs cannot be probed) and 403 for members whose role is insufficient. Owners and admins can edit organisation details; updates require the `version` the client read (optimistic locking enforced by the database via SQLAlchemy `version_id_col`).
- **Consequences:** Approval permissions (Phase 7) extend these roles. Invitations are deferred to Phase 7, when they become useful.

### D-013 · No Redis yet: per-organisation write locks in Postgres; Celery deferred — 2026-12-17

- **Context:** The Sheets API has no transactions. Two writers appending to or rewriting the same tab can interleave, and version checks need a read-then-write that nothing else interrupts.
- **Decision:** All spreadsheet writes for one organisation are serialised by a `WriteLock` (`storage/locks.py`). In Postgres this is a session-level advisory lock (`pg_try_advisory_lock`, polled with a timeout) so it works across processes and containers; with SQLite (local dev, single process) an in-process `asyncio.Lock` per organisation. Idempotency keys live in the platform DB (`idempotency_keys`, migration `0002`). Redis and Celery are not added until background jobs need them (Phase 5).
- **Alternatives:** Redis locks now (an extra service with nothing else to do yet); no locking (lost updates under concurrent writes).
- **Consequences:** Writes for one organisation are sequential, which matches Sheets' own per-spreadsheet quota anyway. The Postgres path is not covered by the automated tests (they use SQLite) and must be checked when Docker runs.

### D-014 · Cell values are written as plain text and read unformatted — 2026-12-17

- **Decision:** Every value is written with `valueInputOption=RAW` as a string (decimals via `str(Decimal)`, dates ISO 8601, enums by value) and read with `UNFORMATTED_VALUE`, then normalised back to strings before Pydantic parses them.
- **Why:** Amounts stay exact (no float rounding, no locale formatting); a value beginning with `=`, `+` or `@` is stored literally, so a malicious vendor name cannot become a formula (formula injection); what is read back is what was written.
- **Consequences:** Columns in Sheets show as text; summing them in Sheets needs `VALUE()`. Reporting is done by LedgerPilot, not by spreadsheet formulas.

### D-015 · Spreadsheet layout and one create-or-repair path — 2026-12-17

- **Decision:**
  - One spreadsheet per organisation ("LedgerPilot Finance DB") in a Drive folder "LedgerPilot — {organisation}", created with the owner's `drive.file` grant. One tab per entity (`storage/schema.py`, fixed `sheetId`s), plus a hidden `_Meta` tab (schema version, organisation id, timestamps).
  - Columns are found **by header name**, not position, so a person reordering columns breaks nothing. Schema changes are additive only: new columns are appended; nothing is renamed or removed automatically.
  - Each row carries `row_hash` (SHA-256 over its data columns). A mismatch means the row was edited by hand; the app notices instead of overwriting blindly.
  - Header rows are frozen and protected with warning-only protection (people can still edit, but Sheets asks first).
  - Creating and repairing are the same code: create an empty file, record its ID immediately, then run an idempotent repair computed by a pure function `plan_repair` (missing tabs, missing columns, meta). Problems that need a person (duplicate column names, a spreadsheet belonging to another organisation, one set up by a newer schema version) are reported as *blocking* and never "fixed" automatically. A renamed column looks like a missing one, so repair appends a fresh column; the old one is left untouched.
- **Consequences:** A crash or timeout halfway through never leaves an orphan file that a retry would duplicate. The status endpoint can explain exactly what is wrong.

### D-016 · Appends are verified before retrying; audit events are best-effort — 2026-12-17

- **Decision:** Google calls retry on 429/5xx with exponential backoff (honouring `Retry-After`) and re-mint the access token once on 401. Appends are *not* retried blindly: after a transient failure the repository looks for the record's id first and only resends if it is absent. Every write appends an `AuditLog` row; if that append fails the write still succeeds and the whole audit event is logged as a structured error so it can be replayed.
- **Why:** An append that timed out may have been applied; resending would duplicate an invoice. Failing a successful write because its audit row failed would make users retry and duplicate data.
- **Consequences:** Audit completeness depends on logs being kept when Sheets is down. Revisit when background jobs exist (Phase 5) — a retry queue fits there.

### D-017 · Roboto replaces Special Elite — 2026-12-17

- **Decision:** At the owner's request the typeface is Roboto (via `next/font`, weights 300/400/500/700). Hierarchy now also uses weight: headings 500 with slight negative tracking; the brand mark 700. Everything else in D-008 (black/orange, square corners, hairlines) stands.

### D-018 · Line items are written as versioned line sets — 2026-12-17

- **Context:** An invoice is one header row (Invoices) plus several line rows (InvoiceItems). Sheets cannot write two tabs atomically, and editing a draft replaces its lines.
- **Decision:** Every line carries a `line_set_id`; the header stores the id of its current set (schema v2 added the column to Invoices, Expenses and both item tabs). A write, under the organisation's write lock: (1) append the new lines in one request, (2) write the header pointing at them (the commit point), (3) delete the superseded set (best effort). Readers only show lines whose set the header names. If step 2 fails for certain, the new lines are removed; if its outcome is unknown (timeout), they are kept, because the header may already point at them.
- **Alternatives:** Lines as JSON inside the header row (unreadable in Sheets, breaks the plan's tab layout); rewriting lines in place (a crash leaves half-old, half-new lines).
- **Consequences:** A crash can leave orphan line rows, never wrong totals; they are invisible and a later edit of the same document prunes them. Deleting rows needed `SheetsRepository.delete_many`, which re-locates rows by id before every attempt (deleting by position is not idempotent; covered by a fault-injection test).

### D-019 · Money: per-line half-up rounding, totals are sums of lines, no currency conversion — 2026-12-17

- **Decision:** `finance/money.py`. Line subtotal = quantity × unit price, rounded to the currency's ISO 4217 minor units (JPY 0, KWD 3, most 2) with ROUND_HALF_UP; line tax = subtotal × rate / 100, rounded the same way; document totals are sums of the rounded lines. Inputs allow 4 decimal places for quantities and unit prices. Discount lines may be negative; a document total may not. Amounts never mix currencies: summaries are per currency, and there are no exchange rates yet.
- **Why:** What the customer sees line by line must add up exactly to the total. Half-up is the invoicing convention. Converting currencies needs a rate source and a policy (whose rate, which date), which is a later decision.
- **Consequences:** The frontend previews amounts with the same algorithm in BigInt (`src/lib/decimal.ts`), so the form shows exactly what the server will save; the server still recomputes everything.

### D-020 · Record lifecycles: only drafts are editable; OVERDUE is derived — 2026-12-17

- **Decision:** `finance/lifecycle.py` holds the transition tables. Invoices: DRAFT → PENDING_APPROVAL → APPROVED → SENT → PARTIALLY_PAID → PAID, with CANCELLED from any state before money is received. Expenses: DRAFT → PENDING_APPROVAL → APPROVED, or CANCELLED; payment status (UNPAID/PAID) is separate. Only drafts can be edited; anything later changes by an explicit action, and approving, returning to draft, cancelling and recording payments are for owners and admins. OVERDUE is never stored: it is shown instead of SENT/PARTIALLY_PAID once the due date has passed in the organisation's time zone.
- **Why:** An approval must refer to exactly what was reviewed (plan §7.3), so approved records can't be edited in place. A stored OVERDUE would go stale in the spreadsheet the day after it was written.
- **Consequences:** Phase 7 replaces the direct "approve" action with the Approvals workflow (version-pinned); the statuses stay. Managers can approve a draft directly so a one-person business isn't forced through a queue.

### D-021 · Duplicates are flagged for a person, not blocked or merged — 2026-12-17

- **Decision:** Creating a customer or vendor that matches an existing one (same tax ID, email, or name after removing case, punctuation and legal suffixes like "Pvt Ltd") returns 409 `possible_duplicate` with the matches and reasons. Expenses do the same for the same vendor plus the same bill number, or the same date and amount. The client can confirm with `?allow_duplicate=true`. Invoice numbers are the exception: they must be unique (`duplicate_invoice_number`). Customers and vendors are archived, never deleted, so history and references stay intact. Creates accept an `Idempotency-Key` header (the UI sends one per form), so a double-submit returns the first record.
- **Why:** Matching is a judgement (two branches of one company can share a name), so a person decides; the system's job is to make sure they notice. Matching is deterministic and explains itself, so later AI-assisted matching (Phases 5–6) has a baseline to build on.

### D-022 · Row hashes skip empty cells; write locks are re-entrant per task — 2026-12-17

- **Decision:** `row_hash` now hashes the row's non-empty data cells by column name (was: every data column by position). Write locks are re-entrant within one asyncio task, tracked in a ContextVar keyed by task, so a service can hold the lock across several repository writes.
- **Why:** With the old hash, adding a column (schema v2) would have made every existing row look hand-edited. The change was made before any records existed in a real spreadsheet. Re-entrancy lets invoice-number allocation plus create, and lines plus header, run as one serialised unit; child tasks inherit the context but not the ownership (covered by a test).

### D-023 · Background jobs: a queue table in the platform database, not Celery/Redis (yet) — 2026-12-17

- **Context:** Phase 5 needs background work (reading a document takes 10–60 s) with retries and no duplicates. The plan names Celery + Redis; D-013 deferred that choice to here.
- **Decision:** `app/jobs/`. Jobs are rows in a `jobs` table (migration 0003). A worker claims a due job with a compare-and-set on (id, status, attempts) and a lease (20 min); a job whose worker died is claimed again when the lease expires, and fails for good if that was its last attempt. Failures back off 5 s → 10 s → … → 5 min, up to 5 attempts; handlers raise `JobError(retryable=…)`. A `dedupe_key` keeps at most one queued/running job per key. Delivery is at-least-once, so handlers re-check state before acting. The worker runs inside the API process by default (`JOBS_IN_PROCESS=true`, wakes immediately on enqueue) or alone with `python -m app.worker`; docker-compose runs it as a separate `worker` service.
- **Why:** No new infrastructure for local development or a small deployment, jobs survive restarts, and the queue is in the same transactional store as the rest of the platform data. The volume (a few documents per organisation per day) is far below where a broker pays off.
- **Alternatives:** Celery + Redis (another service to run and secure, before there is load that needs it); FastAPI BackgroundTasks (lost on restart, no retries).
- **Consequences:** Several workers need Postgres, because the per-organisation write lock (D-012) must be shared between processes; SQLite is for one process. Swapping in Celery later only replaces `JobQueue`/`JobWorker`; handlers stay.

### D-024 · Claude reads documents; the backend decides — 2026-12-17

- **Decision:** One Claude request per document (`integrations/claude_reader.py`, model `claude-opus-5-5`, adaptive thinking, effort `high`, both configurable). Claude reads PDFs (text and scanned pages) and photos directly, so there is no separate OCR library. It classifies the document (sales invoice, bill, receipt, payment confirmation, credit note, other) and copies its fields into a fixed JSON schema enforced by structured outputs (`documents/extraction.py`). Every value is text and "" when absent; amounts stay strings so no float touches money; the model lists fields it is unsure about. Server-side refusal fallback (`fallbacks: "default"`) is on. Validation (`documents/review.py`), contact matching and record proposals (`documents/proposal.py`) are deterministic backend code and run again on every read, so matches follow changes to contacts and records.
- **Why:** Plan §3: AI proposes, never executes; calculations and validation are deterministic. Reading is what the model is good at; deciding what is valid and what matches must be explainable and testable without a model.
- **Consequences:** Needs `ANTHROPIC_API_KEY` (or `ant auth login`). Each document costs one model call; "Read again" makes another. Ambiguous number formats ("1,180.00") are flagged, never guessed.

### D-025 · Documents: Drive holds the file, Sheets the metadata; a record and its document link both ways — 2026-12-17

- **Decision:** Uploads are checked by content (PDF/JPEG/PNG magic bytes; 10 MB, photos 5 MB), fingerprinted (SHA-256; a second upload of the same file is refused with a link to the first), stored in the organisation's Drive folder tagged with the document id (so a lost upload response is recovered by searching for the tag, not by uploading twice), then recorded in the Documents tab and queued. Schema v3 adds `extraction` (JSON), `processing_error`, `processed_at` to Documents. Creating an expense or invoice with `document_id` (from the proposal) writes the record first, then the document's back-link (`linked_entity`, `linked_id`, status LINKED); if that second write is lost, the next read of the document repairs it from the record. A document links to at most one record.
- **Why:** Files never go into cells (plan §5.2). The record's pointer is the source of truth because it is written in the same unit as the record.
- **Consequences:** Existing spreadsheets need one repair (Integrations → Repair) to get the v3 columns.

### D-026 · The copilot is a fixed workflow on the Messages API, not an agent — 2026-12-17

- **Context:** Plan §6: natural-language instructions become proposed transactions, and questions are answered from actual records. The AI must never write directly.
- **Decision:** `services/copilot.py` runs a fixed path. (1) One Claude call (`integrations/claude_copilot.py`, structured outputs, adaptive thinking, effort `COPILOT_EFFORT`, default `medium`, refusal fallback on) turns the message, the last 10 turns and today's date into `Understanding` JSON: intent, entities and, for questions, a topic and period (`copilot/understanding.py`). (2a) A command becomes a **draft** (`copilot/drafts.py`): the backend resolves the customer or vendor (exact, then similar name; otherwise a new contact to create first), splits tax-inclusive amounts, calculates totals with `finance/money.py`, applies dates and terms, and lists its decisions and any problems. The draft is the exact request body of the normal finance API. Nothing is written until the person presses Confirm, and then the browser calls the ordinary create or update endpoint, with that endpoint's validation, duplicate checks, permissions, audit log and (from Phase 7) approvals. (2b) A question runs one of eight fixed read-only queries (`copilot/queries.py`, with the same definitions as the overview). A second, low-effort call phrases a one-to-three-sentence answer from those findings only. Empty results and plain lookups get a deterministic reply, and so does any failure of the phrasing call.
- **Why:** The task is narrow and the steps are known, so an agent loop (the model choosing tools over several turns) or Managed Agents (a hosted agent with a sandbox) would add cost, latency and failure modes without adding ability. A fixed workflow keeps every figure computed by code and testable without a model, and it makes "the AI never writes" true by construction: the copilot has no write path at all.
- **Alternatives:** A tool-using agent with finance tools (harder to bound, and writes would need extra guarding); Managed Agents (meant for long-running, open-ended work with its own compute, which this feature doesn't need).
- **Consequences:** Questions outside the eight topics get a "here is what I can do" reply instead of an improvised answer. Each message costs one model call, plus a cheaper second one for answered questions. Conversations live in the browser tab only and are not stored. New question types are added as a new `Topic` plus a query function.

### D-027 · Approvals: one request per reviewed record version, executed exactly once — 2026-12-21

- **Context:** Plan §7: nothing financial takes effect before an authorised person approves the exact version they reviewed. A change after approval must invalidate it. Execution must be safe against retries, crashes and double clicks.
- **Decision:** An approval request is a row in the organisation's **Approvals** tab (schema v4 adds `operation`, `summary`, `fingerprint`, `submitted_at`, `executed_at`, `execution_error`, `attempts`, `history`). Submitting a draft invoice or expense creates a request pinned to the record version the submit produces, plus a SHA-256 **fingerprint** of the content (counterparty, dates, currency, amounts, notes, every line; not status, version or payments). The pure state machine (`app/approvals/workflow.py`) is the plan's diagram plus two exits: **WITHDRAWN** (the submitter takes it back, or a reviewer returns it to edit) and **SUPERSEDED** (the record changed, so the review no longer describes it). Submit and approve are now workflow-only transitions in `finance/lifecycle.py` (`ApprovalRequired` otherwise). The record pages' `submit` and `approve` actions go through the workflow: `approve` on a draft submits and approves in one step, if the policy allows self-approval.
  - **Decisions** name the request version the person read. Approval re-checks that the record still has the pinned version, status and fingerprint; if not, the request becomes SUPERSEDED and approval is refused (409 `approval_outdated`). Rejecting needs a reason and returns the record to draft.
  - **Execution** (`services/approvals/execution.py`) runs entirely under the organisation's write lock: APPROVED → EXECUTING → COMPLETED. Because the lock is held for the whole run, a request found EXECUTING by someone holding the lock was abandoned by a dead process and is resumed. If the record is already at pinned+1 and APPROVED, an earlier attempt applied it, and it is completed without a second write. Failures record EXECUTION_FAILED with the reason. A delayed backup job (`execute_approval`, 60 s, deduplicated per request, up to 8 attempts with backoff) finishes or retries it; approvers can also retry by hand.
  - **Write order** is chosen to fail closed. Submit writes the request first (idempotency key `approval:{entity}:{id}:{version}`), then moves the record, so a repeat submit completes the move. Reject and withdraw move the record first, then the request. Returning a record to draft or cancelling it supersedes its live requests, including completed ones.
- **Why:** Versions catch every change made through the app; the fingerprint also catches direct spreadsheet edits, which don't bump the version. Keeping requests in the spreadsheet keeps the audit trail where the owner's books are (every write is also in AuditLog). The org lock already serialises writers across processes (D-013), so it doubles as the execution lock with no new mechanism.
- **Alternatives:** Approval flags on the record itself (no history, no pinning); a separate execution lock table (a second lock to keep consistent with the first).
- **Consequences:** Existing spreadsheets need one repair for the v4 columns. Payment execution stays outside the MVP (plan §7.4). RECEIVED / PROCESSING / PROPOSED exist in the state machine for Phase 8 intake but nothing creates them yet.

### D-028 · Approval policy and team invitations — 2026-12-21

- **Decision:** Each organisation has a policy in the platform database (migration 0004): `approvers` is `MANAGERS` (owner and admins, the default) or `OWNERS`, and `self_approval` is on by default (so an organisation of one can work); off means a second person must approve. Members never approve. Only the owner changes the policy and roles. Teammates are invited by email (`invitations` table, 14 days). The invitation becomes a membership at their next sign-in with a verified Google account of that address. Owners and admins invite members, only the owner invites admins. The owner removes anyone but themselves, admins remove members, and anyone except the owner may leave.
- **Why:** Role-based approval needs more than one person, which is why invitations were deferred from Phase 2 (D-012). Restricting policy and role changes to the owner stops an admin from granting themselves approval rights.
- **Consequences:** While the Google OAuth consent screen is in testing, invitees must also be added as test users in Google Cloud. Self-approval checks compare actor strings (`user:<email>`).

### D-029 · Channel connections, tokens and member identities live in the platform database — 2026-12-21

- **Context:** Plan §8: Gmail, Slack and WhatsApp connected per organisation; OAuth tokens never in Sheets. Webhooks arrive at one URL per channel and must be routed to the right organisation, and the person behind a Slack user or a WhatsApp number must be known before anything they say is acted on.
- **Decision:** Migration 0005 adds three tables. `channel_connections`: one per organisation and channel. It holds the routing key `external_account` (Gmail address, Slack team id, WhatsApp phone number id), which is unique per channel, so an account can serve one organisation only. It also holds the Slack bot token or WhatsApp system-user token, Fernet-encrypted like Google refresh tokens, plus per-channel settings (Gmail history id, WhatsApp template) and the last sync and error. Gmail has no token of its own: it uses the connecting user's Google grant, widened with `gmail.readonly` (one refresh token holds Drive and Gmail). `channel_identities`: a member's Slack user id (linked automatically when the Slack profile email matches a member, on first message or first notice) or WhatsApp number (entered by the member in Settings). `channel_notifications`: approval notices sent, with the Slack message ts (to update it after the decision) and WhatsApp delivery status. Owners and admins connect and disconnect. Slack's install state is signed and bound to the user who started it.
- **Why:** Tokens and routing are platform concerns and must not be readable by anyone with the spreadsheet. The messages themselves are business records and go to Sheets (D-030).
- **Consequences:** A WhatsApp number is linked on the member's word (no code is sent to it yet). Claiming someone else's number would only make their messages count as yours, which yields drafts and nothing more. A verification code can be added later. Disconnecting Gmail keeps the Google grant, which still serves Drive.

### D-030 · One message pipeline for every channel; only members give instructions; nothing is written without a person — 2026-12-21

- **Context:** Plan §8.4: a unified message model `{message_id, organization_id, source, sender, content, attachments, received_at, processing_status}` and one processing pipeline. Mail and chats can come from anyone; a forged "pay this" must never become a transaction.
- **Decision:** Adapters (Slack events, WhatsApp webhooks, Gmail sync) only turn their payload into an `IncomingMessage` and queue a `process_message` job, deduplicated on the channel's message id. Webhooks therefore answer in milliseconds, and Slack's and Meta's retries are harmless. The job (`services/channels/pipeline.py`):
  1. Stores the message once in the **Messages** tab (schema v5), idempotent by `message:{external_id}`.
  2. Identifies the sender as a member or not.
  3. Downloads each PDF/JPEG/PNG and files it through the normal document upload (`source` = channel, new `Documents.message_id`), which queues the usual AI read. A duplicate file links to the existing document.
  4. Reads a **member's** text with the copilot (D-026), the same fixed workflow: a command becomes a draft kept on the message (NEEDS_REVIEW, shown in the Inbox with the copilot's draft card), and a question is answered from the records.
  5. Replies in the same Slack DM or thread, or WhatsApp chat (Gmail is read-only, no replies).

  Text from anyone who is not a member is never interpreted: such a message can only bring documents, and on chat channels it gets a "link your account" reply. Gmail is polled every few minutes via history ids (no Pub/Sub). Only relevant mail is taken in: a document attachment, a member sender, or finance words in the subject. Everything else is never stored. The pipeline never writes to the books. A draft becomes a record only when a person confirms it in the Inbox through the finance API, with its validation, duplicate checks, approvals and audit; the message then records what it became.
- **Why:** One path means one set of rules and tests for three channels. Identity before interpretation is the main defence against instruction spoofing (an email "from" a director is just text unless it comes from a member's address). For Gmail, sender addresses can be spoofed, but the damage is limited to a draft a person must confirm.
- **Alternatives:** Per-channel handlers (three copies of the rules); Gmail push via Pub/Sub (lower latency, but a topic, a subscription and a renewal job per deployment); auto-executing confident instructions (against plan §7).
- **Consequences:** Existing spreadsheets need one repair for the v5 columns. Copilot outages make message jobs retry (up to 6 attempts), then mark the message FAILED; a manager can process it again. A lost chat reply is noted on the message, not retried, so it can't repeat.

### D-031 · Approvals in Slack and WhatsApp go through the same service as the web app — 2026-12-21

- **Context:** Plan §8.2–8.3: approval notifications and interactive approval actions in chat, without weakening the rules of D-027 and D-028.
- **Decision:** `ApprovalService` raises events after submit (ask approvers) and after approve, reject or withdraw (update and tell the submitter). It only queues a `notify_approval` job, so it never fails or slows the decision. The notifier finds the approvers (by policy and self-approval) and reaches each on every connected channel where they have an address. On Slack it sends a DM with Approve / Reject (Reject opens a reason dialog, since a reason is required), then updates the message with the outcome and removes the buttons. On WhatsApp it sends interactive buttons within the 24-hour customer-service window, and outside it the organisation's approved template with quick-reply payloads `approve:<id>` / `reject:<id>`; with no template it doesn't send. A pressed button only queues a `channel_decision` job (Slack's 3-second limit). The job identifies the person as a member and calls `ApprovalService.approve/reject` as them, against the request's current version, so policy, four-eyes, version pinning, supersession and audit apply unchanged. The answer goes back in the chat. Sends are recorded per approver, so a retried job doesn't notify twice.
- **Why:** A second decision path would drift from the first. Queuing keeps webhooks fast and makes retries safe.
- **Consequences:** A chat decision applies to the request as it is when the job runs. If the record changed, the request is superseded and the person is told why. Rejections from WhatsApp carry a fixed reason ("Rejected on WhatsApp."). Email notifications are not sent (Gmail is read-only).

### D-032 · The Overview reads each tab once and derives activity from the records — 2026-12-21

- **Context:** Plan §9.1 asks for revenue, outstanding invoices, expenses, pending approvals and recent activity on one screen, and the sidebar needs counts of what is waiting. Every read is a Google Sheets API call, counted against a per-minute quota.
- **Decision:** `GET /finance/overview` loads the seven tabs it needs concurrently, once, and derives the figures, the "waiting" counts and the activity feed from that one snapshot. Activity comes from the records themselves: each invoice, expense, document and message at its last change, and each approval step from the request's history, newest first, 12 items. The sidebar uses `GET /finance/attention` (three tabs, no money). It is refreshed on navigation at most every 20 seconds, on window focus, and every 2 minutes. "Invoiced revenue" is the total of invoices approved, sent, partly paid or paid; cancelled and draft invoices don't count. Members see only their own messages in counts and activity, the same rule as the Inbox.
- **Why:** Reading the AuditLog tab would cost another call that grows without limit. It holds field diffs, not sentences a person reads. The records already say what happened and to what.
- **Consequences:** An edit appears as "Updated", not what changed (the AuditLog keeps that). Activity of deleted rows is not shown. The counts can lag up to 20 seconds behind an action taken elsewhere.

### D-033 · Xero first, behind a provider-neutral adapter; Xero stays the books of record — 2026-12-21

- **Context:** Plan §10: connect to established accounting software (QuickBooks Online, Xero, later TallyPrime) through an adapter, and sync customers, vendors, invoices and expenses with external ID mapping, sync status, error handling and retries. The organisation works in INR.
- **Decision:**
  1. **Xero first.** Intuit closed QuickBooks Online in India in 2023, so it can't serve INR companies; Xero can.
  2. **Adapter.** `app/accounting/` is provider-neutral: the `AccountingAdapter` protocol (authorise, tokens, tenants, accounts, tax rates, contacts, create and void documents) and pure mapping from LedgerPilot records. `XeroAdapter` (`app/integrations/xero.py`) is the only provider code. TallyPrime has no public API, so it will need a small connector agent on the customer's machine that calls LedgerPilot over HTTPS; the same protocol applies.
  3. **Storage.** Tokens live encrypted in the `accounting_connections` database table (as D-029), never in the sheet. A rotated refresh token is committed at once. The external ID map and sync log live in the sheet's **AccountingSync** tab (schema v6): one row per record with Xero's id and number, status, attempts, failures and a short history. Business records are not changed.
  4. **What syncs.** Invoices approved, sent, part paid or paid, and approved expenses, dated on or after `sync_from` (default: the connect date). They become ACCREC invoices and ACCPAY bills. Contacts are found by exact name or created. A synced record that is cancelled is deleted (draft) or voided (approved) in Xero; paid ones are refused. Each line's tax rate must match a Xero rate with the same percentage that applies to revenue or expenses (ties go to the lowest code), or the record fails with a message. Drafts are the default; sync is off until a manager checks the accounts and turns it on.
  5. **Safety.** The row is saved PENDING before the create call, and every create carries `Idempotency-Key` = hash of organisation, record and failure count. An answer lost in transit is therefore retried without creating a duplicate, while a fixed refusal gets a fresh key. Outages and 429s retry the job with backoff. Revoked access marks the connection ERROR and stops. Refusals count as failures; after 3 a person presses Retry. At most 20 records per run, then a continuation job.
  6. **Triggers.** Approval (10 s later), an applied approval, "Sync now", turning sync on, and a poller every 15 minutes. All share one deduplicated job per organisation.
- **Why:** The accounting system must remain authoritative (plan §10.1), so LedgerPilot only pushes finished records and never overwrites Xero. Keeping the map in the sheet keeps the customer's data in one place they can read. Idempotency keys are the only way to make "did it get created?" safe without reading Xero first.
- **Alternatives:** QuickBooks first (unavailable in India); two-way sync (conflicts with "authoritative"); mapping in the DB (hidden from the customer); posting as approved by default (mistakes would reach the ledger directly).
- **Consequences:** Payments, credit notes, attachments and contact updates are not synced yet. A record edited after it was sent is not resent. Xero's granular scope names were not verified against a live app (configurable via `XERO_SCOPES`). Spreadsheets need one repair for v6.

### D-034 · Security hardening: organisation guard, body and rate limits, headers, idle sessions — 2026-12-21

- **Context:** Plan §11 asks for API authentication, organisation isolation, input validation and session security to be checked, not assumed. The review ([security.md](security.md)) found that routes checked membership inside each service, so a request body could be validated (422) before a stranger was refused, and the Gmail connect redirect reached Google before the role check. There was no limit on request size or rate, and no idle timeout.
- **Decision:**
  1. **Organisation guard.** Every router under `/organizations/{organization_id}` is mounted on one `APIRouter` with the `organization_guard` dependency: no session → 401, not a member → 404. It runs before any body is read. Role checks stay in the services. `tests/test_access_control.py` walks every route in the OpenAPI schema and fails if any is reachable without a session or by another organisation's member.
  2. **Body limits.** 1 MiB for JSON; multipart gets `MAX_UPLOAD_MB` plus 64 KB. Checked from Content-Length and counted while streaming. 413 `payload_too_large`. The middleware is the innermost one, because BaseHTTPMiddleware wraps exceptions raised inside a receive wrapper.
  3. **Rate limits.** An in-memory sliding window per instance (`app/core/rate_limit.py`): sign-in 20/min per IP, copilot 20/min, uploads 60/min, provisioning and checks 10/min, backups 4/min, restores 2/min per user. 429 `rate_limited` with Retry-After. `RATE_LIMITS_ENABLED=false` turns them off.
  4. **Headers.** API: nosniff, no-referrer, COOP, Permissions-Policy, `Cache-Control: no-store`, `default-src 'none'` CSP and `X-Frame-Options: DENY`, HSTS when cookies are secure. A document's file allows framing only by the frontend. Frontend: a CSP that allows only the API origin, `frame-ancestors 'none'`, HSTS in production.
  5. **Sessions.** Signed out after `SESSION_IDLE_HOURS` (72) without use, besides the 14-day lifetime. `last_seen_at` is written at most every 5 minutes. People can see their signed-in devices, end one, or sign out everywhere else.
- **Why:** One guard in one place can't be forgotten by a new route, and the generated test catches it if it is. Limits are cheap and stop the costly paths (AI calls, Drive copies) from being abused.
- **Alternatives:** A Redis rate limiter (shared across instances, but one more service to run; worth it when there are several API instances); a WAF (outside the code, still advisable in production).
- **Consequences:** With N API instances the effective limit is N times higher. The frontend CSP still needs `'unsafe-inline'` for Next.js's inline scripts.

### D-035 · Logs are redacted; error monitoring is optional Sentry with no personal data — 2026-12-21

- **Context:** Plan §11 asks for structured logs and error monitoring. Logs and error reports are copies of data that leave the database, and a token in a URL or an exception message would leak with them.
- **Decision:** Every log record passes through `RedactingFilter` (`app/core/observability.py`), which masks bearer tokens, `token=`/`code=`/`secret=`-style values, JSON token fields and known key prefixes. When `SENTRY_DSN` is set, the API and the worker send errors to Sentry with request bodies, cookies, headers, query strings and user data turned off, and each event goes through the same redaction. Tracing is off unless `SENTRY_TRACES_SAMPLE_RATE` is set. A job that gives up is logged at ERROR, a retry at WARNING.
- **Why:** Monitoring is useful only if turning it on is safe. Sentry is the common default and self-hostable. Leaving it off by default keeps local use free of external services.
- **Alternatives:** OpenTelemetry to a collector (more set-up for one service); no monitoring (failures would only be seen by the owner in Settings).
- **Consequences:** Redaction is pattern-based, so a new kind of secret needs a new pattern. Sentry events have less context than usual (no request bodies).

### D-036 · Spreadsheet backups are Drive copies; restore switches to a copy and keeps the current sheet — 2026-12-21

- **Context:** The spreadsheet is the books. People can edit it by hand, and Google keeps version history, but restoring a version by hand restores every tab at once with no record in LedgerPilot. Plan §11 asks for backup and recovery procedures.
- **Decision:** A backup is a Drive copy of the spreadsheet in the organisation's folder, named with the date, tagged with an app property and recorded in `spreadsheet_backups`. Automatic backups run weekly (on by default, switchable in Settings) and the last 8 are kept; older ones go to the Drive bin. Managers can back up at any time; manual backups are never pruned. **Restore** (owner only) first backs up the current sheet ("before restore"), then copies the chosen backup as the new spreadsheet, points the organisation at it, renames the old one "(replaced …)" without deleting it, pauses accounting sync, and runs provisioning so the copy is at the current schema. Download is Drive's xlsx export.
- **Why:** A copy is a complete, readable snapshot in the customer's own Drive, with no new storage. Restoring to a copy instead of overwriting means nothing is ever lost: going back is another restore. Accounting is paused because records in Xero may be newer than the restored books.
- **Alternatives:** Export to our own storage (data leaves the customer's Drive); overwrite the live sheet from the copy (destroys the newer state, and is slow for many tabs); rely on Google's version history alone (no schedule, no audit, all-or-nothing).
- **Consequences:** A restore loses whatever changed after the backup; the "before restore" copy holds it. Links to the old spreadsheet stop being the live one. Backups count against the owner's Drive quota.

### D-037 · Scheduled integrity checks, housekeeping and database-enforced job de-duplication — 2026-12-21

- **Context:** The sheet can be edited outside LedgerPilot, so references and totals can drift. Jobs, sessions and idempotency keys grow without bound. The concurrency tests showed that duplicate webhook deliveries could enqueue the same job twice, because the "is one already active?" check and the insert were not atomic.
- **Decision:**
  1. **Integrity.** A daily check per organisation (and "Check now") validates each row against the schema and runs `check_consistency` (`app/finance/consistency.py`): references to customers, vendors and documents exist; invoice totals match their current lines; approvals and sync rows point at real records. The latest report is kept in `integrity_reports` and shown in Settings. It only reports; it never changes the sheet.
  2. **Housekeeping.** Daily: expired or idle sessions, succeeded jobs older than 14 days, failed jobs older than 90 days and idempotency keys older than 30 days are deleted.
  3. **Job de-duplication.** A partial unique index on `jobs(dedupe_key)` for QUEUED and RUNNING jobs. `enqueue` retries when the insert hits it, so concurrent enqueues return the one job.
  4. **Monitoring.** Settings → Background work shows waiting, running and failed jobs, with Retry. `GET /health/jobs` returns 503 when the oldest waiting job is more than 10 minutes late.
- **Why:** Checks that only report are safe to run unattended; fixing is a person's decision. A database constraint is the only check that holds under concurrency and across processes.
- **Consequences:** Partial indexes are supported by SQLite and Postgres (the two supported databases). A check reads every tab once a day per organisation.

### D-038 · Pilot deployment: one server with Docker Compose and Caddy; Redis for shared rate limits — 2026-12-22

- **Context:** Plan §12: containerise, deploy the API, frontend and workers, configure HTTPS, domain, Redis, logging and monitoring. The pilot is 3–5 companies. The owner chose one server over Cloud Run or a PaaS.
- **Decision:** `deploy/compose.yml` runs Caddy (the only public service, automatic Let's Encrypt), the frontend, the API, a worker service, Postgres, Redis and a `db-backup` service (nightly `pg_dump`, 14 kept). A one-off `migrate` service runs before the API and workers. `deploy.sh` builds, backs up the database, migrates, starts and waits for readiness. Addresses come from one `DOMAIN` value (`app.` and `api.` subdomains). Redis holds the rate-limit counters (`REDIS_URL`, an atomic Lua sliding window), so limits hold across API instances. If Redis is down, requests are allowed and a warning is logged, rather than locking everyone out of sign-in. Redis also joins the readiness check. CI (GitHub Actions) runs the backend tests on SQLite and on Postgres, the frontend checks, a dependency audit and both image builds.
- **Why:** One server is the cheapest setup that is still reproducible (everything in the repo) and easy to move: the same images run behind a load balancer later. Caddy removes certificate work. Jobs and locks already live in Postgres (D-013, D-023), so Redis has one job and needs no persistence.
- **Alternatives:** Cloud Run with Cloud SQL and Memorystore (managed, but about $60 a month minimum before any traffic); Render or Railway (least work, vendor-specific config); Kubernetes (far beyond the pilot's needs); Celery on Redis for jobs (the Postgres queue already does what is needed, D-023).
- **Consequences:** One server is a single point of failure. Recovery means a new server, `./deploy.sh` and a database restore, guided by uptime alerts. Deploys interrupt requests for a few seconds. Images are built on the server: no registry, and the server needs about 2 GB of memory to build the frontend.

### D-039 · Pilot feedback in the app, read by the operator from the command line — 2026-12-22

- **Context:** Plan §12 deliverables include user feedback, and the pilot validates extraction accuracy among other things. Founders won't write e-mails about each wrong field. They will press a button while looking at it.
- **Decision:** "Send feedback" at the foot of the sidebar opens a dialog with a kind (Problem, AI got it wrong, Idea, Other) and a message. The current path (no query string) is attached. `POST /organizations/{id}/feedback` stores it in the `feedback` table (any member, 10 a minute). The operator reads it with `python -m app.cli feedback [days]`. `python -m app.cli pilot-report [days]` counts organisations, active people (`users.last_seen_at`), finished and failed background work by kind, and feedback by kind. Both read only the platform database.
- **Why:** In-app feedback carries context (who, which organisation, which page). The command line needs no admin interface, so there is no new privileged role to secure. Messages may quote financial details, so they are never logged or sent to third parties.
- **Alternatives:** An external form or chat widget (a third party sees customer messages, and a script is needed on every page); an admin screen in the app (a new privileged role); e-mail (no context, easy to lose).
- **Consequences:** Only someone with server access reads feedback. Replies go by e-mail or the weekly call. The report doesn't measure extraction accuracy directly (corrections happen in the sheet-backed review); the pilot measures it with feedback and month-end reconciliation ([launch.md](launch.md)).

### D-040 · Production on Vercel (frontend) and Render (API, Postgres, Key Value) — 2026-12-22 — *superseded by D-041*

- **Context:** After D-038, the owner chose managed platforms over running a server: Vercel for the Next.js frontend and Render for the backend. The repository is on GitHub, and CI passes.
- **Decision:**
  - `render.yaml` defines one Docker web service in Singapore. It runs the API and the background jobs together (`JOBS_IN_PROCESS=true`).
  - Migrations run as the pre-deploy command.
  - The health check is `/api/v1/health`.
  - Render deploys only after GitHub CI passes (`autoDeployTrigger: checksPass`).
  - Render Postgres 17 and a free Key Value instance (rate limits) are internal only.
  - `SECRET_KEY` is generated by Render. The encryption key, addresses and provider secrets are asked for once (`sync: false`).
  - The app maps Render's `postgresql://` URL to asyncpg.
  - Vercel builds `frontend/`, runs server code in `sin1`, and gets `NEXT_PUBLIC_API_URL` at build time.
  - Both sites must be subdomains of one owned domain (`app.` on Vercel, `api.` on Render), because the session cookie is shared through `COOKIE_DOMAIN`.
- **Why:** No server to patch, managed database backups, deploys from git, and per-service rollback. One web service with jobs in-process is enough for the pilot and halves the Render bill. A separate worker is a short addition when needed. The same Docker image as D-038 is used, so the one-server path stays available.
- **Alternatives:** Vercel rewrites proxying `/api` to Render under one Vercel domain. That avoids the custom-domain requirement, but adds a hop, OAuth and webhooks would have to go through Vercel, and Vercel's request-size limits would affect uploads. Also considered: everything on Render (a Node service for the frontend); the frontend on Render as a static site (not possible: the app needs Next.js server features).
- **Consequences:** Preview deployments on `*.vercel.app` can't sign in. Costs are per service (the smallest paid web service and database, plus Vercel). The `db-backup` service and `deploy.sh` (D-038) aren't used here; Render's database backups replace them. Plan names were left out of the blueprint, so Render applies its defaults; check them on the first apply.

### D-041 · Everything on Render without a domain: the app forwards the API — 2026-12-22 — *hosting superseded by D-042; the forwarding stays*

- **Context:** The owner wants to deploy everything on Render and doesn't want to buy a domain. On `*.onrender.com`, the app and the API would be two different sites to a browser. That breaks the shared sign-in cookie (D-040 needed a custom domain for this reason).
- **Decision:**
  - **Two Render web services**, `ledgerpilot-app` (the Next.js Docker image) and `ledgerpilot-api` (API with jobs in-process, pre-deploy migrations), plus Postgres 17 and a free Key Value, all in Singapore. `render.yaml` defines them.
  - **The browser only talks to the app.** A route handler (`src/app/api/v1/[...path]/route.ts`) forwards every `/api/v1/*` request to the API over Render's private network (`API_INTERNAL_HOSTPORT`). It streams bodies, passes through redirects and every `Set-Cookie`, and drops connection-level headers. The frontend image defaults to `NEXT_PUBLIC_API_URL=/api/v1`. The frontend's security headers skip `/api`, so the API's own headers apply.
  - **One address setting.** The backend derives `FRONTEND_URL`, `CORS_ORIGINS`, `PUBLIC_API_URL` and `GOOGLE_REDIRECT_URI` from one `APP_URL`, the app's address. Google, Slack, WhatsApp and Xero all use that address.
  - **Vercel is dropped.**
- **Why:** Same-origin removes the cookie and CORS problems without a domain. Forwarding in our own Next.js server (not a platform rewrite) has no platform body or time limits we don't control, and works the same locally in Docker. A domain can be added later by changing `APP_URL`.
- **Alternatives:**
  - The API serving the frontend's static export: not possible, since the app needs the Next.js server.
  - Both in one container behind a small proxy: one service, but two processes in it and an unusual image.
  - Vercel rewrites (D-040's alternative): platform limits on body size and time.
- **Consequences:**
  - Every API call makes one extra hop inside Render's network (a few milliseconds).
  - If the app is down, the API can't be reached from browsers. Webhooks also go through the app.
  - Node's fetch refuses `Expect: 100-continue`, which some clients send for uploads over 1 MB, so the proxy drops it. That bug was found while testing with the production image.
  - When a request is refused without its body being read, the proxy reports "too large" for bodies over 1 MB.
  - Preview deployments are not configured.

### D-042 · Free hosting with no card: one Render free service, Supabase Postgres, a pinger — 2026-12-22

- **Context:** The owner's card was declined, so paid Render plans (D-041) aren't possible. Everything must run on free plans that don't ask for a card.
- **Decision:**
  - **One free Render web service** builds `deploy/render/Dockerfile`, which holds the Next.js app and the API. `start.sh` runs the migrations, starts the API on `127.0.0.1:8000` and Next.js on `$PORT`, and ends the container if either process stops. The D-041 forwarding route now forwards to localhost.
  - **No addresses to configure.** `APP_URL` defaults to Render's `RENDER_EXTERNAL_URL`. `FORWARDED_ALLOW_IPS=127.0.0.1`, so only the web app can set the client address.
  - **The database is Supabase Free**, through its session pooler. That route is IPv4, which Render needs, and keeps sessions, which the advisory write lock needs. The app strips `channel_binding` from hosted URLs and maps `sslmode`.
  - **Region: Render Frankfurt, Supabase Ireland (`eu-west-1`).** Every page makes several database queries, so the two must be close (about 25 ms apart).
  - **No Redis.** In-memory limits are exact for one instance.
  - **A cron-job.org ping every 10 minutes** keeps the service awake, so jobs and pollers run.
  - **CI builds the combined image.**
- **Why:**
  - Render's free allowance (750 instance hours a month) keeps exactly one service awake all month, so the app and the API must share a container.
  - Render's free Postgres expires after 30 days. Neon's free compute hours would run out with the job worker polling all day. Supabase Free is always on while it is used.
  - The container uses about 200 MB of the 512 MB, measured locally.
- **Alternatives:**
  - Two free Render services: the hour allowance runs out mid-month.
  - Hugging Face Spaces: free and roomy, but not meant for hosting a business app.
  - Fly.io, Railway, Koyeb, Google Cloud Run and Oracle all want a card or a billing account.
- **Consequences:**
  - Deploys and restarts interrupt for a minute or two.
  - No shell on the free plan: operator commands run locally against the Supabase URL.
  - No automatic database backups on Supabase Free: export monthly.
  - A second free service in the same Render account would run out the hours.
  - Moving to paid plans later is a one-line change, or the D-041 two-service setup.
