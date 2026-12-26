# Decision log

Short records of choices that shape the codebase, newest last. Each entry describes how things work **now**: a reversed decision is rewritten or removed, and git history keeps the old text. Numbers never change, because the code refers to them. Missing numbers (D-006, D-007, D-040) were retired.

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

### D-008 · Visual language — 2026-12-17 · *typeface superseded by D-017*

- **Decision:** Black-dominant dark theme, single orange accent (`#ff6a00`), Special Elite typeface everywhere, square corners (Tailwind radius scale removed), 1px hairline borders, no shadows or gradients. Details in [design-system.md](design-system.md).

### D-009 · A platform database alongside Google Sheets — 2026-12-17

- **Context:** Each organisation's business records live in its own spreadsheet (plan §2). But something must record who the users are, which spreadsheet belongs to which organisation, login sessions, and encrypted OAuth tokens — and the plan forbids tokens in Sheets. A spreadsheet cannot be its own index.
- **Decision:** A small SQL database for *platform* data only: `users`, `user_sessions`, `google_credentials`, `organizations`, `memberships`. SQLAlchemy 2 (async) + Alembic migrations. SQLite for local development, Postgres in Docker and production. Business records (invoices, expenses, …) still go to Sheets from Phase 3.
- **Alternatives:** A "master" spreadsheet (no constraints, no encryption story, slow); an external auth provider (adds a vendor, still needs tenant → spreadsheet mapping).
- **Consequences:** One more service in production (managed Postgres). It also gives Phase 3 a natural home for idempotency keys and per-organisation write locks, and makes the eventual Sheets → Postgres move (plan §11) incremental. Platform services use SQLAlchemy directly; the `Repository[T]` protocol remains the seam for business records.

### D-010 · Server-side sessions in an HTTP-only cookie — 2026-12-17

- **Decision:** After Google sign-in the backend creates a session row and sets `lp_session` (random token; only its SHA-256 is stored), `HttpOnly`, `SameSite=Lax`, `Secure` in production, 14-day expiry. Locally the browser calls the API at `localhost:8000` with `credentials: "include"` (same site as `localhost:3000`). In production the browser talks to one origin and the web app forwards `/api/v1` (D-041), so the cookie is host-only.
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
- **Decision:** All spreadsheet writes for one organisation are serialised by a `WriteLock` (`storage/locks.py`). In Postgres this is a session-level advisory lock (`pg_try_advisory_lock`, polled with a timeout) so it works across processes and containers; with SQLite (local dev, single process) an in-process `asyncio.Lock` per organisation. Idempotency keys live in the platform DB (`idempotency_keys`, migration `0002`). Background jobs use a Postgres table, not Celery (D-023).
- **Alternatives:** Redis locks now (an extra service with nothing else to do yet); no locking (lost updates under concurrent writes).
- **Consequences:** Writes for one organisation are sequential, which matches Sheets' own per-spreadsheet quota anyway. CI runs the whole suite on Postgres too. The advisory lock needs a session-mode connection: on Supabase, the session pooler (D-042).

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
- **Consequences:** With several API instances, set `REDIS_URL` to share the counts (D-038); production runs one instance, where memory is exact. The frontend CSP still needs `'unsafe-inline'` for Next.js's inline scripts.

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
- **Consequences:** A restore loses whatever changed after the backup; the "before restore" copy holds it. After an owner restored an empty backup by mistake (2026-12-22): the first automatic backup is taken a week after the organisation is created (not at once, when the sheet is empty), "Back up now" is a visible button, and a restore needs RESTORE typed, with the backup's date and what will leave the live sheet spelled out. Links to the old spreadsheet stop being the live one. Backups count against the owner's Drive quota.

### D-037 · Scheduled integrity checks, housekeeping and database-enforced job de-duplication — 2026-12-21

- **Context:** The sheet can be edited outside LedgerPilot, so references and totals can drift. Jobs, sessions and idempotency keys grow without bound. The concurrency tests showed that duplicate webhook deliveries could enqueue the same job twice, because the "is one already active?" check and the insert were not atomic.
- **Decision:**
  1. **Integrity.** A daily check per organisation (and "Check now") validates each row against the schema and runs `check_consistency` (`app/finance/consistency.py`): references to customers, vendors and documents exist; invoice totals match their current lines; approvals and sync rows point at real records. The latest report is kept in `integrity_reports` and shown in Settings. It only reports; it never changes the sheet.
  2. **Housekeeping.** Daily: expired or idle sessions, succeeded jobs older than 14 days, failed jobs older than 90 days and idempotency keys older than 30 days are deleted.
  3. **Job de-duplication.** A partial unique index on `jobs(dedupe_key)` for QUEUED and RUNNING jobs. `enqueue` retries when the insert hits it, so concurrent enqueues return the one job.
  4. **Monitoring.** Settings → Background work shows waiting, running and failed jobs, with Retry. `GET /health/jobs` returns 503 when the oldest waiting job is more than 10 minutes late.
- **Why:** Checks that only report are safe to run unattended; fixing is a person's decision. A database constraint is the only check that holds under concurrency and across processes.
- **Consequences:** Partial indexes are supported by SQLite and Postgres (the two supported databases). A check reads every tab once a day per organisation.

### D-038 · Optional Redis for shared rate limits; CI on every push — 2026-12-22

- **Context:** In-memory rate limits (D-034) count per process, so several API instances multiply the limit.
- **Decision:** When `REDIS_URL` is set, rate limits use Redis (an atomic Lua sliding window) and Redis joins the readiness check. If Redis is down, requests are allowed and a warning is logged, rather than locking everyone out of sign-in. Unset, counts stay in memory. The local Docker stack (`docker-compose.yml`) sets it; production on Render free (one instance, D-042) doesn't need it. CI (GitHub Actions) runs the backend tests on SQLite and on Postgres, the frontend checks, a dependency audit and the image builds.
- **Alternatives:** Redis always (an extra service for one instance); a one-server Docker Compose deployment with Caddy (built first, then dropped for the free hosting in D-042; it is in git history).
- **Consequences:** Scaling to several API instances is setting `REDIS_URL`; jobs and locks already share Postgres (D-013, D-023).

### D-039 · Pilot feedback in the app, read by the operator from the command line — 2026-12-22

- **Context:** Plan §12 deliverables include user feedback, and the pilot validates extraction accuracy among other things. Founders won't write e-mails about each wrong field. They will press a button while looking at it.
- **Decision:** "Send feedback" at the foot of the sidebar opens a dialog with a kind (Problem, AI got it wrong, Idea, Other) and a message. The current path (no query string) is attached. `POST /organizations/{id}/feedback` stores it in the `feedback` table (any member, 10 a minute). The operator reads it with `python -m app.cli feedback [days]`. `python -m app.cli pilot-report [days]` counts organisations, active people (`users.last_seen_at`), finished and failed background work by kind, and feedback by kind. Both read only the platform database.
- **Why:** In-app feedback carries context (who, which organisation, which page). The command line needs no admin interface, so there is no new privileged role to secure. Messages may quote financial details, so they are never logged or sent to third parties.
- **Alternatives:** An external form or chat widget (a third party sees customer messages, and a script is needed on every page); an admin screen in the app (a new privileged role); e-mail (no context, easy to lose).
- **Consequences:** Only someone with the database URL reads feedback (on Render free, from their own machine against Supabase). Replies go by e-mail or a call. The report doesn't measure extraction accuracy directly; the pilot measures it with feedback and month-end reconciliation.

### D-041 · The web app forwards the API, so production has one origin — 2026-12-22

- **Context:** Without a domain, the app and the API on `*.onrender.com` would be two different sites to a browser (`onrender.com` is on the Public Suffix List). That breaks the session cookie and needs CORS.
- **Decision:**
  - **The browser only talks to the app.** A route handler (`src/app/api/v1/[...path]/route.ts`) forwards every `/api/v1/*` request to the API (`API_INTERNAL_URL`, in production `127.0.0.1:8000` in the same container, D-042). It streams bodies, passes through redirects and every `Set-Cookie`, and drops connection-level headers. The frontend image defaults to `NEXT_PUBLIC_API_URL=/api/v1`. The frontend's security headers skip `/api`, so the API's own headers apply.
  - **One address setting.** The backend derives `FRONTEND_URL`, `CORS_ORIGINS`, `PUBLIC_API_URL` and `GOOGLE_REDIRECT_URI` from one `APP_URL`. Google, Slack, WhatsApp and Xero all use that address.
- **Why:** Same-origin removes the cookie and CORS problems without a domain. Forwarding in our own Next.js server has no platform body or time limits, and works the same locally in Docker. A domain can be added later by changing `APP_URL`.
- **Alternatives:** The API serving a static export of the frontend (not possible: the app needs the Next.js server); a platform rewrite such as Vercel's (body-size and time limits).
- **Consequences:**
  - If the web app is down, the API can't be reached from browsers. Webhooks also go through the app.
  - Node's fetch refuses `Expect: 100-continue`, which some clients send for uploads over 1 MB, so the forwarder drops it.
  - When a request is refused without its body being read, the forwarder reports "too large" for bodies over 1 MB.

### D-042 · Free hosting with no card: one Render free service, Supabase Postgres, a pinger — 2026-12-22

- **Context:** The owner's card was declined, so paid hosting isn't possible. Everything must run on free plans that don't ask for a card.
- **Decision:**
  - **One free Render web service** builds `deploy/render/Dockerfile`, which holds the Next.js app and the API. `start.sh` runs the migrations, starts the API on `127.0.0.1:8000` and Next.js on `$PORT`, and ends the container if either process stops. The web app forwards `/api/v1` to it on localhost (D-041).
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
  - Moving to a paid plan later is a one-line change in `render.yaml`.

### D-043 · Invoice PDFs are made on the server from the organisation's invoice details — 2026-12-22

- **Context:** The owner asked for "save as PDF" on invoices. An Indian invoice needs the seller's legal name, address and GSTIN, the buyer's GSTIN, the place of supply, and payment details. The organisation stored only its name.
- **Decision:**
  - **Invoice details** (`InvoiceProfile`, `app/finance/invoice_profile.py`): legal name, address, GSTIN, email, phone, bank, account name and number, IFSC, UPI ID, terms. Stored as JSON in `organizations.invoice_profile` (migration 0009), edited in Settings by owners and admins through the normal organisation update (version-checked). GSTIN and IFSC formats are checked, and a GSTIN's state code must be known.
  - **Content is pure** (`app/finance/invoice_document.py`): "TAX INVOICE" when the seller has a GSTIN, else "INVOICE". The place of supply comes from the customer's GSTIN, else the seller's state. INR amounts use lakh grouping and are also written in words. Drafts (and invoices awaiting approval) carry a DRAFT watermark, cancelled ones CANCELLED.
  - **Rendering** (`services/finance/invoice_pdf.py`) uses reportlab: an A4 page in the app's style adapted to paper (white, black text, one orange rule, hairlines, square corners). `GET /organizations/{id}/invoices/{iid}/pdf` returns it as an attachment named after the invoice number. Any member may download.
- **Why:** A server-made file is the same everywhere and can later be emailed, sent on WhatsApp or Slack, or saved to Drive next to the invoice. reportlab is pure Python, so it works the same on Windows and in the Render image. Keeping the content in a pure module makes every printed value testable without reading PDFs.
- **Alternatives:** The browser's print dialog on a print-styled page (no library, but results vary by browser and the server can't send it); HTML-to-PDF engines such as WeasyPrint (system libraries that are awkward on Windows and add to the image).
- **Consequences:**
  - Tax is shown per line (rate and amount), not split into CGST/SGST/IGST, and lines have no HSN/SAC codes yet.
  - The built-in Helvetica font covers Latin text only: names in other scripts (e.g. Devanagari) and the ₹ sign don't print, so amounts carry the currency code. Embedding a font such as Noto Sans would fix it.
  - The PDF is made on each download. Approved invoices also get a stored copy in the customer's Drive folder (D-044).

### D-044 · The Drive folder is arranged by customer and vendor — 2026-12-23

- **Context:** Everything sat loose in the organisation's Drive folder: the spreadsheet, every backup, every uploaded or emailed document. The owner asked for a structure with customers, vendors and miscellaneous expenses.
- **Decision:**
  - **Layout** (pure rules, `app/finance/drive_layout.py`): the live spreadsheet stays at the top. `Inbox/` holds documents not linked yet. `Customers/<name>/` holds documents linked to an invoice, plus invoice PDFs. `Vendors/<name>/` holds documents linked to an expense with a vendor. `Miscellaneous expenses/` holds expenses without one. `Other documents/` holds archived documents and ones read as "other". `Backups/` holds spreadsheet backups and replaced spreadsheets.
  - **A reconcile pass** (`services/maintenance/drive_folders.py`, job `arrange_drive`) reads the books and makes Drive match: it creates missing folders, renames party folders and moves files. It is safe to repeat. Folders and PDFs are tagged with app properties (organisation and key), so a lost response never makes a duplicate.
  - **Invoice PDFs** are saved for approved, sent, paid and cancelled invoices. A PDF is refreshed in place (same file and link) when the invoice, its customer or the invoice details change. It shows the stored status, so an invoice turning overdue doesn't rewrite the file.
  - **Triggers:** a successful change under documents, invoices, expenses, customers, vendors, approvals, copilot, backups or the organisation itself queues a pass 20 s later (router dependency). So do document reading, approval execution, channel messages and backups. The hourly maintenance poll queues one as a safety net. Passes are deduplicated per organisation.
- **Why:** A reconcile pass is simpler and more robust than moving files inside each action: actions stay fast and never fail because of Drive, and anything missed is fixed on the next pass.
- **Alternatives:** Moving files inline when linking (many code paths, partial failures); year folders (offered, not chosen).
- **Consequences:**
  - Files arrive in the top folder and are filed within about 20 s.
  - A file a person moves out of LedgerPilot's folders is left there.
  - Folders of deleted parties are not removed.
  - Each pass reads five tabs and lists the app's Drive files: about one pass an hour per organisation, plus one per burst of changes.

### D-045 · The spreadsheet shows only finance data, in light colours — 2026-12-23

- **Context:** The owner found the sheet hard to read: empty tabs first, technical columns (ids, versions, row hashes, JSON), a black header, and no customer or vendor names on invoices and expenses.
- **Decision:**
  - **Visible tabs**, in this order: Invoices, Expenses, Customers, Vendors, Documents. Line items, Messages, Approvals, AccountingSync, AuditLog and _Meta are hidden (still there, under the sheet's tab list).
  - **Visible columns:** each tab lists its `shown` columns in `schema.py`. The rest stay in the sheet for the app but are hidden.
  - **Headers read as labels** ("Invoice number"). `column_key` maps a label or a key back to the key, so the repository, the integrity check and repair accept both.
  - **Light style:** a soft peach header, white and near-white row bands, light tab colours (grey for hidden tabs). It is applied when `_Meta.style_version` differs from `STYLE_VERSION`, so bumping it restyles every sheet on its next repair.
  - **Names:** `Invoices.customer_name` and `Expenses.vendor_name` (schema 7) are saved with each record. The Drive folder pass (D-044) fills them on old rows and updates them after a rename.
  - **Removed:** the empty Organizations, Users and Jobs tabs. Repair deletes them if empty; if someone typed into one, it is hidden instead.
- **Why:** The sheet is both the app's storage and the owner's view of the books. Hiding, instead of moving data elsewhere, keeps one source of truth and the existing safety checks (row hash, versions) intact.
- **Consequences:**
  - Amounts are stored as text (RAW writes, which block formula injection), so they aren't number-formatted.
  - After upgrading, a sheet answers "needs repair" until it is repaired once (Settings → Spreadsheet → Repair), as with every schema change.
  - A person can still unhide anything from the sheet's menus.
  - New rows are no longer written with Google's `values:append`. With hidden columns it guessed the table started at column B and shifted every new invoice one column right, so the app could not read it. The repository now writes each new row to an exact range below the last used row, from column A, and grows the tab when it is full. A fixed range is idempotent, so a lost response is simply retried.

### D-046 · Copilot voice input uses the browser's speech recognition — 2026-12-24

- **Context:** The owner's boss wants to speak requests to the copilot. The owner asked that no LLM be used to turn speech into text.
- **Decision:**
  - A **Speak** button next to the copilot's message box uses the browser's Web Speech API (`frontend/src/lib/use-speech-input.ts`). Words appear in the box as they are recognised and are added after anything already typed.
  - Nothing is sent automatically: the person stops, reads the text, fixes it if needed and presses Enter.
  - Languages: English (India) and Hindi, switched with EN / हिं next to the button. The choice is remembered in the browser.
  - Where the browser has no working speech recognition (Firefox, Brave), the button still shows; pressing it says to use Chrome, Edge or Safari.
  - `Permissions-Policy` allows the microphone for the site itself only (`microphone=(self)`).
- **Why:** No server code, no API key, no cost, and no audio passes through LedgerPilot.
- **Alternatives:** A speech model on our server (Whisper or a hosted API): costs money or server capacity and handles audio we would rather not hold. A model in the browser (e.g. Whisper on WebAssembly): a large download for each user.
- **Consequences:**
  - Chrome and Edge send the audio to Google's or Microsoft's speech service to recognise it, and need an internet connection. Safari recognises on the device. This is the browser's doing, not a call by LedgerPilot.
  - Recognition quality depends on the browser and the microphone. Amounts are best said as numbers ("twenty-five thousand rupees") and checked before sending.
  - The microphone works only over HTTPS or on localhost (production is HTTPS).

### D-047 · Bank and cash accounts (banking, part 1) — 2026-12-24

- **Context:** The owner wants Tally-style banking: money received and paid should land in a named account (HDFC, cash, a card), each with a balance. Bank statement import and reconciliation are part 2; live bank feeds (RBI Account Aggregator) are not planned.
- **Decision:**
  - **Accounts** (`BankAccounts` tab): a name, a kind (bank, cash, card, wallet), optional bank name, account number and IFSC, a currency, an opening balance on an opening date, and one default account. Accounts are archived, never deleted.
  - **Transactions** (`BankTransactions` tab): one row per movement of money, always a positive amount with a direction (in or out) and a kind:
    - `RECEIPT`: a payment recorded on an invoice.
    - `PAYMENT`: an expense marked as paid.
    - `TRANSFER_OUT` / `TRANSFER_IN`: the two halves of a transfer between accounts (e.g. a cash withdrawal), sharing a `transfer_id`.
    - `DEPOSIT` / `WITHDRAWAL`: any other money in or out, typed in by hand.
  - **Balance** = opening balance + money in − money out, over posted transactions. Calculated on read, never stored.
  - **Invoices:** recording a payment names the account, the date and a reference (UTR or cheque number). It writes a `RECEIPT` and raises the invoice's amount paid, as before.
  - **Expenses:** marking one as paid (or saving it as "already paid") names the account it was paid from and writes a `PAYMENT` for its total. Marking it unpaid voids that payment.
  - **Mistakes are voided, not deleted.** Voiding a receipt lowers the invoice's amount paid again (status Partially paid, or Sent when nothing is left). Voiding a payment marks the expense unpaid. Voiding one half of a transfer voids both.
  - **One currency per account.** A record in another currency can't be paid into or from it.
  - **Who:** owners and admins add accounts and record or void entries; every member can see them.
  - **Without accounts nothing changes:** until the first account exists, payments are recorded as before, with no transaction. Once accounts exist, the default account is used when none is named.
  - **Copilot:** "Received 25,000 from ABC into HDFC" drafts a payment on the right invoice; "paid by cash" on an expense names the cash account; "What's our bank balance?" lists the balances.
  - **Sheet upgrade:** the spreadsheet schema goes to 8. The hourly maintenance pass (and the one after each change) repairs a sheet whose schema is older, if nothing blocks the repair, so nobody has to press Repair after an update.
- **Why:** Money is only useful with an account attached: "how much is in HDFC?" is the first question Tally answers. Recording the account at the moment money moves (on the invoice, on the expense) keeps one source of truth: the invoice's amount paid and the receipts always agree.
- **Alternatives:** A payments tab without accounts (no balances). Storing balances on the account (drifts after a hand edit or a failed write). Double-entry ledgers (more than a founder needs before reconciliation exists).
- **Consequences:**
  - Payments recorded before accounts existed have no transaction. They can be entered by hand as a deposit if the balance should include them; the opening balance is the simpler fix.
  - Bank charges and interest are entered as withdrawals or deposits, or as expenses paid from the account.
  - Foreign-currency receipts into an INR account need a conversion that part 1 doesn't do.
  - Statement import, matching and reconciliation come in part 2.


### D-048 · Employees and onboarding (HR, part 1) — 2026-12-25
- **Context:** The owner wants HR inside LedgerPilot: onboarding, reimbursements, offboarding and salary with TDS, in four parts (H1–H4). Part 1 is onboarding: an owner or admin adds an employee by name and role, sends them a 24-hour link by hand, the employee fills in their details and Aadhaar/PAN images, and gets a welcome email with an E-ID card.
- **Decision:**
  - **Records:** an `Employees` tab (sheet id 122) holds the employee register. The sheet shows code, name, designation, department, status, joining date, email and phone; personal details stay in hidden columns. The full Aadhaar number is never stored: only its last 4 digits (it is checked with the Verhoeff checksum, then dropped). PAN is stored in full because salary TDS (H4) needs it.
  - **Secrets stay out of Sheets:** the onboarding token (SHA-256 only), the portal PIN (scrypt) and failed attempts live in a platform table, `employee_access`, like OAuth tokens (D-011).
  - **Employee code:** `<PREFIX>-<0001>`. The prefix is 3 letters from the organisation's name, unique across organisations (`organizations.employee_prefix`), so the code alone identifies the organisation at the employee portal (H2). Codes are never reused.
  - **The link:** `/join/<token>`, random 32 bytes, valid 24 hours, single use. Making a new link invalidates the old one. An invalid, used or expired link gets the same answer, so links can't be probed. Opening and submitting it are rate limited by IP.
  - **The form:** personal and contact details, emergency contact, PAN, Aadhaar, optional bank details (for salary), a photo for the ID card, Aadhaar front (back optional) and PAN images, a 6-digit portal PIN, consent to keep the data for employment records (DPDP Act 2023), and acceptance of the company's terms and policies, shown in full on the form. Files are checked by content (JPEG/PNG; PDF for Aadhaar and PAN), at most 5 MB each; the photo is opened only as JPEG, PNG or WebP. The request may be up to about 21 MB (four files), so the body-size limit is raised for `/join/` only.
  - **Policies:** each organisation keeps its policies text, signatory name and title in `organizations.hr_profile` (Settings → HR). A starting template ships in `app/hr/assets/default_policies.txt` and is meant to be reviewed by the owner's lawyer or CA. The form submits the version it showed (a SHA-256 prefix of the text); if the policies changed while it was open, the employee must read them again. The acceptance time and version are saved on the employee.
  - **Files:** in the organisation's Drive, `HR/<code> <name>/`, tagged with the employee id so a failed upload is found, not repeated. The Drive arrange pass (D-044) leaves them alone. Images are shown only to owners and admins, through the API, never cached.
  - **Welcome email, joining letter and E-ID card:** after a successful submission a background job draws the card (Pillow, bundled Roboto font) and the joining letter (a PDF on the organisation's letterhead with the accepted policies as Annexure A), saves both in the employee's folder, and emails them from the organisation's connected Gmail. Sending needs `gmail.send`, which Connect Gmail now asks for; a mailbox connected before must be reconnected once. If sending is impossible, the employee is still onboarded and the employee page says why, with a Resend button and the card to download.
  - **Who:** only owners and admins see or change employees. Members don't see the section. Personal fields are written to the audit log as "(private)", not their values.
- **Why:** The sheet stays the business record the owner can read; secrets and keys stay in the database; the data that identity theft needs (full Aadhaar) is never kept.
- **Alternatives:** Collect the full Aadhaar number (not needed for payroll; UIDAI rules discourage storing it). Name + code as the portal login (anyone who saw the ID card could sign in; a PIN was chosen). A transactional email service (another account and key; company Gmail chosen).
- **Consequences:** Gmail must be reconnected once to send. In Google Cloud, `gmail.send` must be added to the consent screen's scopes. Aadhaar/PAN images live in the owner's Drive: anyone the LedgerPilot folder is shared with can open them, so the folder should not be shared widely.

### D-049 · Employee portal and reimbursements (HR, part 2) — 2026-12-25
- **Context:** Employees need a small place of their own: sign in with the code on their E-ID card, see their details and documents, and claim back money they spent on work, with a receipt or a reason. An owner or admin approves or rejects; approved claims must land in the books, Drive and Sheets.
- **Decision:**
  - **Portal sign-in:** `/portal`, employee code + the 6-digit PIN chosen at onboarding. The code is typed loosely (`ddl-1` = `DDL-0001`). Wrong code and wrong PIN get the same answer and take the same time (a dummy scrypt hash). After 5 wrong PINs in a row the code is locked 15 minutes, after 10 one hour, after every further 5 one day (423 `portal_locked`). Sign-in is rate limited by IP (10/min). Only ACTIVE employees with access can sign in.
  - **Portal session:** a separate cookie `lp_portal` (random, SHA-256 stored in `employee_sessions`, 12 hours, HttpOnly, SameSite=Lax), scoped to the API path `/api/v1/portal`, so it never reaches the rest of the API and an employee can never act in the app. The app's own session cookie gives no access to the portal either.
  - **PIN:** the employee changes it with the current PIN (other devices are signed out). A forgotten PIN: an owner or admin makes a one-time **PIN reset link** on the employee page (`/portal/reset/<token>`, 24 hours, SHA-256 stored, a new link replaces the old). Using it sets the new PIN, clears the lock and signs out every device.
  - **Claims:** a `Reimbursements` tab (sheet id 123), numbers `RMB-0001`. An employee picks a date (not in the future, not older than a year), a category, a description and an amount (up to 10,00,000), and adds a receipt (JPEG, PNG or PDF, at most 5 MB, checked by content) or writes why there is none (at least 10 characters). Receipts go to the employee's Drive folder, tagged `receipt:<claim id>`. Submitting uses an Idempotency-Key, so a retry can't file a claim twice. The employee can withdraw a claim while it waits.
  - **Approval books an expense:** an owner or admin approves (choosing the expense category; a default comes from the claim's category) or rejects with a reason. Approving creates an APPROVED expense with source `reimbursement`, vendor "Name (CODE)", reference the claim number, idempotency key `reimbursement:<id>`. Paying records the expense as paid from a bank or cash account (D-047), so the passbook and balances move. A claim reads Paid once its expense is paid, whichever screen paid it.
  - **Emails:** the employee gets an email from the company Gmail when a claim is approved, not approved, or paid (job `reimbursement_notice`, one per claim and event). A failure to send is logged and never blocks the decision.
  - **Who:** only owners and admins see claims (sidebar HR → Reimbursements, a count of waiting claims on the overview and sidebar). Employees see only their own.
  - **Sidebar:** sections are grouped into **Finance** and **HR**, each a collapsible group; the choice is remembered in the browser, and the group of the open page always stays open.
- **Why:** The employee portal needs only what an employee should see, so a separate, path-scoped session keeps it apart from the app by construction. Booking approved claims as ordinary expenses keeps one set of books: reports, banking and Xero see them without special cases.
- **Alternatives:** Employee accounts with Google sign-in (many employees have no company Google account). Claims kept outside the expenses (a second ledger to reconcile). Email OTP for the PIN reset (no email service per employee; the manager hands the link over like the onboarding link).
- **Consequences:** The portal is only as strong as a 6-digit PIN plus the lockout; HR should hand out reset links in person or on a trusted channel. Approval emails need Gmail with `gmail.send` (D-048).

### D-050 · Salary and offboarding (HR, part 3) — 2026-12-25
- **Context:** The owner wants the salary recorded when an employee is added, and an easy way to let someone go: their last day, a relieving letter, and their portal access wound down.
- **Decision:**
  - **Salary:** one figure, the **monthly gross**, entered by an owner or admin when adding an employee (required) and editable later. The employee never types it. It is kept in a hidden column of the Employees tab and written to the audit log as "(private)". The joining letter gains **Annexure B: Salary** (monthly and yearly gross, deductions as the law requires). Amounts print as "INR 45,000.00", because the letter font has no rupee sign. The employee sees it in the portal. Payroll (H4) will split it into components.
  - **Recording an exit:** on the employee page, **Offboard…**: the reason (resigned, let go, contract ended, retired, other), the resignation date (resigned only, optional, not in the future), the last working day (not before joining, at most 180 days ahead, may be in the past) and a private note. While the day is ahead the employee shows as **Leaving**; the exit can be changed or cancelled.
  - **The last working day:** a job queued for 18:00 that day (organisation's time zone) marks the employee **EXITED**, files the relieving letter in their Drive folder and emails it from Gmail. A job whose day no longer matches (changed or cancelled exit) does nothing. Leaving never waits on the email: a failure shows on the employee page with Resend.
  - **The relieving letter:** one page on the letterhead, dated the last working day. Neutral wording for every reason: it confirms the relieving and the period of employment, says the full and final settlement follows company policy, and thanks the employee only when they resigned, retired or finished a contract. Owners and admins can preview it before the day.
  - **Portal after leaving:** read-only from the day after the last working day: the employee can sign in, download the ID card, joining and relieving letters, and follow their claims, but can't make or withdraw claims. Access ends 90 days after the last working day (`employee_access.access_ends_at`). Sign-in and sessions stop then; the "access has ended" message is shown only after a correct PIN, so it tells a guesser nothing. Owners and admins can still decide and pay the leaver's claims.
  - **People list:** status Leaving or Left with the date; people who left are listed last.
- **Why:** Dates decide access, so access is right even if the server sleeps through 18:00 (Render free) and the job runs late. Keeping the leaver's record and documents meets the duty to keep employment records; the portal closing after 90 days limits what a stale PIN can reach.
- **Alternatives:** A full salary structure now (deferred to H4, by the owner's choice). Ending portal access on the last day (the owner chose 90 days read-only). An experience certificate and a full and final statement (not chosen for now).
- **Consequences:** Employees added before this have no salary until someone edits it in. Migration 0012 adds `access_ends_at`; the Employees tab gains columns (schema version 11), added to existing sheets automatically. The employee's file list in the API now shows only what they uploaded.

### D-051 · Salary and TDS (HR, part 4) — 2026-12-25
- **Context:** The owner wants monthly payroll with income tax deducted at source under Indian law, and a record their boss can check of which employee had TDS held in which month, and which did not.
- **Decision:**
  - **Scope:** new tax regime only; TDS only (no PF, ESI or professional tax). Outputs: payslips and the monthly TDS amount to deposit with its challan. The quarterly return (Form 138, formerly 24Q) and the annual certificate (Form 130, formerly Form 16) are left to the CA; the TDS register gives them the figures.
  - **Rates:** one dated table per tax year in `app/payroll/tax_tables.py` (2025-26 and 2026-27): slabs nil to 4 lakh, then 5/10/15/20/25/30% in 4-lakh steps; standard deduction 75,000; rebate up to 60,000 when taxable income is at most 12 lakh, with marginal relief just above; surcharge 10/15/25% above 50 lakh / 1 crore / 2 crore with marginal relief; cess 4%. A Budget that changes them adds a table; old tables are never edited. A month whose tax year has no table can't be run.
  - **Pay:** monthly gross x paid days / days in the month (joining and leaving months pro-rated; unpaid leave in whole or half days), plus one-off additions (bonus, arrears). No one-off deductions. Whole rupees, halves up. Components for the payslip: Basic and HRA as percentages of regular pay (50% and 20% by default, an HR setting), Special allowance the rest. Under the new regime the split does not change the tax.
  - **Monthly TDS:** project the year's salary (earlier months of the tax year + opening figures + this month + the regular gross for each month left until March or the last working day), work out the year's tax, take off TDS already held, divide by the months left including this one. Never below zero or above the month's pay. Tax not held in one month is therefore spread over the months after it; in the leaving month all that is due is held.
  - **Held or not held:** every payslip records `tds_computed` (what LedgerPilot worked out), `tds` (what was actually held) and `tds_status`: **HELD**, **NIL** (no tax due) or **NOT_HELD** (tax was due, but a manager chose not to deduct it this month). Holding a different amount, or nothing, needs a reason, shown on the payslip and in the **TDS register**: per employee and month, salary, worked-out and held TDS, status, reason and challan; and per employee for the year, months held, not held and nil.
  - **Opening figures:** per employee, salary and TDS earlier in the tax year (a previous employer, or months paid by hand), counted in "so far".
  - **Runs:** one per month, in order, never for a future month; the first may be any month up to the current one. DRAFT (edit payslips; Recalculate keeps what was entered) → APPROVED (two approved expenses, both "Salaries and benefits": net pay to staff, and TDS owed to the Income Tax Department, due the 7th of the next month or 30 April for March; idempotency keys `payroll:<run>:net` / `:tds`) → PAID (the net-pay expense paid from an account; each payslip filed in the employee's Drive folder and emailed). The challan (BSR code 7 digits, serial 5 digits, date, amount at least the TDS held) pays the TDS expense.
  - **Storage:** Sheets tabs PayrollRuns and Payslips (schema version 12); Employees gains `opening_tax_year`, `opening_gross`, `opening_tds`. Pay figures are private fields: the audit log records that they changed, not their values.
  - **Portal:** employees see and download payslips of paid months only.
- **Why:** Recomputing the year every month is how payroll software spreads TDS evenly and corrects itself after a raise, a bonus or a skipped month. Keeping both the worked-out and the held amount makes "held / not held" auditable. TDS is part of the salary cost, so both expenses use the salary category, not taxes.
- **Alternatives:** The old regime and investment declarations (not chosen). Generating Form 138/130 data (left to the CA for now). One expense for gross pay (two show what is owed to whom and when).
- **Consequences:** Rates for 2026-27 rest on secondary sources (the CBDT site refused automated access); the CA confirms before relying on them, and the app labels outputs as prepared for the CA. At most 200 people per run (the line limit of one expense). Rounding to the nearest 10 rupees (section 288B) is not applied to monthly TDS; the CA confirms.

### D-052 · Renamed to Datadensity office; the help book moves into the repo — 2026-12-25
- **Context:** The app moves to the organisation's GitHub and is deployed from there under its own name. Every database was cleared first, so nothing old has to keep working.
- **Decision:**
  - **What people see is "Datadensity office":** screens, page titles, emails, letters, payslips, invoice PDF metadata, the Drive folder ("Datadensity office — <organisation>"), the spreadsheet ("Datadensity office Finance DB"), Slack and WhatsApp replies, the AI prompts and the docs. The brand mark shows "D". Earlier decision entries and plan.md keep the old name as history.
  - **Machine names stay `ledgerpilot`:** Drive file properties (`ledgerpilot_*`), database and Docker names, package names, the Render service, the rate-limit key prefix, the browser storage key. Changing them would only break lookups.
  - **Help book:** the script that builds it is `docs/help-book/build.py`. `--url` prints the deployment's address; without it the book leaves a line to write it on. It adds a first-time setup section for the owner. Fonts: Segoe UI on Windows, DejaVu Sans on Linux, otherwise Helvetica.
- **Why:** A rename touches only what people read; identifiers nobody sees are cheaper to keep than to migrate. The book was built from a script outside the repo, so the organisation could not rebuild it for its own address.
- **Alternatives:** Renaming every identifier too (no benefit, risk of missed lookups). Keeping the book script outside the repo (nobody else could update it).
- **Consequences:** A spreadsheet or Drive folder made before the rename keeps its old name (the app finds files by property, not name). The Google OAuth consent screen, Slack app and WhatsApp display names are set in those consoles: name them "Datadensity office" when creating them ([setup.md](setup.md)).

### D-053 · The onboarding link is emailed to the new employee — 2026-12-25
- **Context:** Managers had to copy the onboarding link and send it themselves. The owner wants to enter the new employee's email and have the app send it.
- **Decision:**
  - **Add employee** asks for the **personal email** (required). It is saved on the employee, and the onboarding form starts with it (the employee can correct it).
  - The link is emailed **within the request**, from the organisation's connected Gmail, right after it is made: "Your onboarding at <company>", a **Fill in my details** button, the plain address, what to keep ready, and the expiry in the organisation's time zone. **Email a new link** on the employee page does the same with a fresh link.
  - The response says `emailed_to`, or `email_error` with the reason (Gmail not connected, sending not allowed, Google not responding, Gmail refused). The link is always shown once to copy, so a failed email never blocks onboarding.
  - The database is committed before sending, so the link works the moment the email lands. Sending happens outside the organisation's write lock.
- **Why in the request, not a job:** only a hash of the link's token is stored. A job would have to make a new link, which would silently kill the one on screen; sending at once also lets the manager see the result immediately.
- **Alternatives:** A background job with the token in its payload (keeps a live secret in the jobs table). Email optional (the owner wants it entered every time).
- **Consequences:** Adding an employee takes a second longer with Gmail connected. Employees added before this have no email until someone edits it in; their "New link" works as before (copy and send).

### D-054 · Browser end-to-end tests with Playwright — 2026-12-26
- **Context:** The API tests cover the backend, but nothing exercised the screens: a renamed button or a broken page reached production unnoticed. Production now holds real data, so the tests must never touch it.
- **Decision:**
  - Playwright tests in `frontend/e2e/`, one file per flow, run one after another (one backend, one database).
  - The frontend is a **production build** in `.next-e2e` (`NEXT_DIST_DIR`), served with the API behind its own `/api/v1` proxy, as on Render.
  - The backend is the real app started by `backend/tests/e2e_server.py`: the API tests' fakes for Google, Claude, Slack, Meta and Xero, a throwaway SQLite file, jobs in-process, rate limits off, and test-only `/__e2e` endpoints (reset, sign-in identity, inbox, queued AI answers, sent mail). Test code lives under `backend/tests`, which the production image never copies.
  - CI runs the suite on every push.
- **Alternatives:** Mocking the API in the browser (misses the real backend and proxy). Running against a staging copy of production (real Google accounts and AI calls, slow, costly, flaky).
- **Consequences:** A full run takes about a minute after the build. New screens should come with a flow in `e2e/`.

### D-055 · One mailbox per organisation, replaced only when confirmed — 2026-12-26
- **Context:** An organisation has one Gmail connection: its mail is read for everyone and HR emails go out from it. Any owner or admin could press **Connect Gmail**; for an admin that silently swapped the owner's mailbox for their own.
- **Decision:**
  - Integrations shows the connected mailbox and, when different, who connected it.
  - The person who connected it sees **Reconnect** (to add a permission). Anyone else sees **Use my mailbox instead**, which asks first, naming both addresses and what changes (whose mail is read, which address HR emails come from).
  - The server enforces it: `/integrations/gmail/connect` refuses (`gmail_connected_by_other`) when another person's mailbox is connected, unless the request carries `replace=true`. Reconnecting one's own mailbox is never asked.
  - Spreadsheet and Drive are unchanged: one spreadsheet per organisation, in the owner's Drive, used through the owner's Google grant (D-011), whoever is working.
- **Alternatives:** Only the owner may connect Gmail (too strict: an admin may run the finance mailbox). One mailbox per person (a bigger change; may come with email memory).
- **Consequences:** The channels response gains `connected_by_me`. Nothing stored changes.

### D-056 · Mail memory: the copilot searches the company's email — 2026-12-26
- **Context:** The owner wants to ask the copilot anything about their email, for example "bring out all the 250000rs+ invoices from my mail", or find an email from what it was about when the words are forgotten. Gmail's own search matches words, can't filter by an amount, and doesn't read attachments. Some invoices arrive in the body of an email, under a subject without a finance word ("Your order #4411").
- **Decision:**
  - **Only new mail.** Every email that reaches the inbox after Gmail is connected is kept (drafts, spam, bin, chats and mail sent only to others are not). Older mail is never copied; for it the copilot falls back to Gmail's own search by words, reading only the list of matches.
  - **Where:** three platform tables, never the Sheet: `mail_messages` (who, subject, when), `mail_chunks` (the email's text and its PDFs' text in pieces of about 1,500 characters), `mail_facts` (what the document reader found in emailed documents). The `index_mail` job fills the first two; `process_document` records the facts when it reads a document that came by email.
  - **Exact amounts, no extra AI cost:** amounts come from the document reader, which already reads every emailed document for the Documents page. "Invoices over 2.5 lakh" is a database filter on `mail_facts.amount`, in one currency (the organisation's unless the question names one).
  - **Invoices in the email body:** an email with no attached document whose text has invoice words and an amount with a currency (`channels/rules.invoice_in_body`) is written as a PDF (`channels/email_pdf.py`) and filed like an attachment: it appears in Documents, can become an expense, and its amount reaches `mail_facts`.
  - **Search:** the copilot's reading gains a `mail` topic with what to look for (plus its other words for it), kind, sender, amounts and dates. With an amount or a kind it filters `mail_facts`; otherwise it merges a search by words (Postgres full-text) with a search by meaning (Voyage AI vectors) by reciprocal rank fusion, keeping matches by meaning only when close enough. The answer is phrased from the matching snippets only, and each row links to the email in Gmail.
  - **Search by meaning is optional:** with `VOYAGE_API_KEY` set, pieces get 512-dimension vectors from `voyage-4-lite` ($0.02 per million tokens, the first 200 million free). Without it, search is by words. Pieces kept before the key was set get their vectors later, 256 at a time with each new email.
  - **Never stops a deploy:** migration 0013 only adds tables. On Postgres it also tries to enable pgvector (in a savepoint); if the database refuses, it skips the vector column and the app keeps vectors as JSON, compared in Python over the newest 5,000 pieces. Tested on Postgres with pgvector, without it, and with a user not allowed to create extensions.
  - **Who:** owners and admins search (the mailbox is the company's); members are told so. Only the owner can **Forget mail memory** (Integrations); nothing is deleted from Gmail.
- **Why not Claude reading every email:** billed per email for mail that is mostly not finance. The reader already reads the documents that matter.
- **Why Voyage AI:** Anthropic has no embeddings model and recommends Voyage; the key is separate and cheap.
- **Alternatives:** Copying the whole mailbox (the owner asked for new mail only; heavy for a large mailbox). Gmail search only (no amounts, no attachments, words only). A separate vector database (one more service; pgvector is in Supabase already).
- **Consequences:** The database grows with mail: roughly 5–15 KB per email with vectors, so about 150 MB for 10,000 emails (Supabase's free plan has 500 MB). Mailboxes connected before this release are kept from the deploy onwards. Scanned documents and photos are found through what the reader read from them, not their own text.

### D-057 · Copilot chats are kept, with New chat and a history — 2026-12-26
- **Context:** The copilot's conversation lived only in the page. Opening another section, or reloading, lost it; the person had to ask again (a billed AI call) and a draft confirmed earlier showed its **Create draft** button again.
- **Decision:**
  - **Kept on the server**, in two platform tables (never the Sheet): `copilot_chats` (whose, title, when) and `copilot_chat_messages` (each turn: the person's words, the copilot's full reply with its draft or table, or why there was no reply). Migration 0014 only adds tables.
  - **Private to the person.** Another member of the organisation, its owner too, gets "not found". Chats go when the person or the organisation is deleted.
  - **The server keeps the conversation.** `POST /copilot` takes `chat_id`; without one it starts a chat, titled with the first message (no AI call). The model is shown the words of the last 10 turns of that chat. `history` in the request is used only without a chat, for older clients.
  - **Leaving mid-answer loses nothing.** The question is saved before the AI call. A reopened chat whose last question has no reply yet (under 2 minutes old) shows "Reading your books…" and checks every 3 seconds.
  - **Drafts remember what they became.** When a draft is saved (and when it is submitted for approval) the page records the link (`PUT …/chats/{chat}/messages/{message}/saved`, paths inside the app only), so a reopened chat shows **Open …** and not a second **Create draft**.
  - **The page:** a history column (**New chat**, chats newest first, delete), the chat in the address (`?chat=`), and the last chat reopened on coming back (kept per organisation in the browser).
- **Alternatives:** Keeping chats in the browser only (lost on another device, and a reply that arrives after leaving the page is lost). AI-written titles (a billed call per chat for little gain).
- **Consequences:** The database grows with use: a few KB per turn. A failed reply is kept too (with its reason) and left out of what the model sees.

### D-058 · Company memory: email, Slack, WhatsApp and documents, years back — 2026-12-26
- **Context:** The owner wants everything the organisation says and files, on email, Slack and WhatsApp, kept in one place and found at once by asking, including records two years old. The mail memory (D-056) held new email only.
- **Decision:**
  - **One memory, four sources** (`mail_messages.source`): `email` (received **and sent**), `slack`, `whatsapp`, `document` (uploaded, or sent through a chat). The tables keep their `mail_*` names; `gmail_id` is now the item's key whatever the source. Migration 0015 only adds columns and a table.
  - **The past comes in too, into the memory only.** Past email never reaches the Inbox, Documents or the AI reader; D-056's rule stands. Imports go newest first in small jobs that remember where they are (`memory_imports`), so a restart loses nothing. `MemoryPoller` starts them, restarts lost ones, and looks at Slack again daily for missed messages. `MEMORY_HISTORY_YEARS` (3; 0 = everything) sets how far back.
  - **No AI bill for the past.** Kind, amount and number of past and sent invoices are read by rules (`mail_memory/estimate.py`), marked `estimated`, and the copilot says they are. What the document reader read always replaces them.
  - **Slack:** the app joins every public channel (Slack shows that it joined) and reads a private one only when someone invites it. It asks for five more permissions, so a workspace connected earlier must be reconnected; until then the panel says so.
  - **WhatsApp:** messages to the business number are kept as they come. Meta gives an app nothing else, so older chats, groups and personal numbers come in through WhatsApp's own **Export chat** file, one item per day of the chat. A newer export of the same chat adds only what is new.
  - **Answers from the memory are private.** Owners and admins only, and in Slack only in a direct message with the app: a reply in a channel would show the company's mail to everyone in it.
  - **Links that let someone in are not kept.** Onboarding and PIN-reset addresses in the app's own sent mail are stored as "[link]".
  - **Fast over years of records:** each search word is looked up in the index by itself and rare words count more. Ranking with Postgres's `ts_rank` read every matching text again: 2 to 3 seconds for common words over 30,000 pieces, now under 0.2.
  - **Room:** past imports pause at `MEMORY_MAX_MB` (350, leaving room on Supabase's free 500 MB); new items are always kept. The size is the smaller of the tables' size and an estimate from the number of pieces, because Postgres doesn't shrink a table after **Forget everything**.
- **Alternatives:**
  - An unofficial WhatsApp Web client to read every chat: against WhatsApp's terms and gets numbers banned.
  - Reading employees' Slack direct messages: needs Slack's Enterprise plan and is a privacy decision for the company, not a feature.
  - Reading the past with Claude: billed per email, mostly for mail that isn't finance.
  - Asking Gmail and Slack at question time instead of storing: no amounts, no text of attachments, nothing by meaning.
- **Consequences:** The database fills with history: see the sizes in [operations.md](operations.md). Staff should be told that public channels and the company mailbox are kept and searchable ([security.md](security.md)). Scanned PDFs and photos from the past have no text to search; only new ones go through the reader.
