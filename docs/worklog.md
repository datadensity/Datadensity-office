# Work log

One entry per working session, newest first.

---

## 2026-12-22 — Phase 12: deployment and initial launch

**Done**
- Owner's choices: one server with Docker Compose; no domain yet (placeholders); local git with a first commit; Docker Desktop started for the build.
- Deployment:
  - `deploy/` (compose with Caddy, frontend, API, worker, Postgres, Redis, db-backup, migrate; Caddyfile; `deploy.sh`; backup and restore scripts; env templates);
  - Redis rate limiter (`RedisRateLimiter`; fails open; readiness check) with keys hashed from the session cookie;
  - `env_ignore_empty` in settings;
  - Redis in the local compose too;
  - `.github/workflows/ci.yml`.
- Pilot: `feedback` table and route (migration 0008, plus `users.last_seen_at`); `app/services/pilot.py`; `app.cli feedback` and `pilot-report`; "Send feedback" dialog in the sidebar.
- Tests can run on Postgres (`TEST_DATABASE_URL`, a fresh schema per test).
- Docs:
  - new: deployment.md, launch.md;
  - decisions D-038 and D-039;
  - updated: operations (database restore on the server, Redis down, server lost), security, production readiness, testing, architecture, development, design system, READMEs.

**Found and fixed**
- Migration 0007 used `server_default=1` for a boolean. SQLite accepts that; Postgres refuses it, so it would have failed on the first production deploy. Found by running the suite on Postgres.
- Python edits on Windows had written CRLF line endings into 129 files. That broke the backup script inside its Linux container. Normalised them to LF and added `.gitattributes`. Memory updated.
- The backup taken when the container started ran before the migrations and saved an empty database. It was replaced by a backup inside `deploy.sh`, taken just before migrating.
- "Active people" counted sessions, which are deleted at sign-out. It now uses `users.last_seen_at`.

**Verified**
- 323 backend tests on SQLite and on Postgres 17; ruff clean; `alembic check` clean; frontend typecheck, lint and build; `pip-audit` and `npm audit` clean.
- Production stack on this machine with `DOMAIN=localhost`: HTTPS, health, Redis rate limit, dump and restore. Then removed, with its volumes and throwaway env files. The temporary test Postgres containers were removed too.

**Not verified / open**
- No real server, domain or production Google client yet. Not pushed to GitHub, so CI hasn't run.

**Next:** owner buys a domain and creates a server, then follows deployment.md; then the first pilot customer (launch.md).

---

## 2026-12-21 — Phase 11: testing, security and reliability

**Done**
- Tests: `test_concurrency.py` (simultaneous requests on the app's own loop), `test_access_control.py` (every OpenAPI route), `test_maintenance.py`, and additions to jobs, health, auth and security. Fake Drive gained file copies.
- Security: router-level organisation guard; Gmail connect role check; body size limits; rate limits; API security headers and frontend CSP; idle sessions with device list; `app.cli reencrypt`; log redaction; optional Sentry. Dockerfile reads `FORWARDED_ALLOW_IPS` from the environment.
- Reliability: `app/services/maintenance/` (monitor, backups and restore, integrity, housekeeping, scheduler, key rotation); `app/finance/consistency.py`; migration 0007 (backups, integrity reports, `last_seen_at`, `automatic_backups`, partial unique index on active job keys); `/health/jobs`.
- Frontend: Settings panels Signed-in devices, Backups, Spreadsheet check, Background work; error screens.
- Docs: security.md, operations.md, production-readiness.md, testing.md; decisions D-034–D-037; architecture, design system, development, `.env.example`.

**Found and fixed while testing**
- Five simultaneous WhatsApp deliveries queued four jobs: the active-job check and insert were not atomic. Fixed with the partial unique index and a retry on conflict.
- Strangers got 422 (body validated) before 404; the Gmail connect sent outsiders to Google. Fixed by the router-level guard and a role check.
- The body limit returned 400, because exceptions from a receive wrapper are wrapped in an ExceptionGroup by BaseHTTPMiddleware. Fixed by making it the innermost middleware.

**Verified**
- 318 backend tests pass; ruff clean; `alembic check` clean; local DB upgraded to 0007. Frontend typecheck, lint, build. Headers checked on the running servers.
- Stopped my own leftover `next start` (from an earlier restart) that held port 3000.

**Not verified / open**
- Real Sentry, Postgres, `pip-audit` / `npm audit`; frontend has no unit tests; rate limits are per instance.

**Next:** owner walks through the new Settings panels; then Phase 12 (deployment and launch).

---

## 2026-12-21 — Phase 10: accounting software (Xero)

**Done**
- Backend: `app/accounting/` (adapter protocol, mapping), `integrations/xero.py`, `services/accounting/` (connections, setup, sync, jobs, events). Migration 0006 (accounting_connections). Schema v6 (AccountingSync columns). Routes `/accounting` and `/integrations/xero/*`. Approvals queue a sync after approval and after applying. `runtime.pollers()` runs Gmail and accounting pollers. Decision D-033.
- Frontend: Integrations → Accounting software (Xero row, settings form, Later rows) and Sync log; `SyncBadge`; accounting panel on invoice and expense pages.
- Docs: `setup/xero.md`, decisions, architecture, design system, development, progress.

**Verified**
- 287 backend tests pass (7 new, against `tests/fake_xero.py`); ruff clean; `alembic check` clean. Frontend typecheck, lint, build. Local DB upgraded to 0006; servers restarted.
- Stopped my own orphaned `next start` (from the Phase 9 restart) that kept port 3000.

**Not verified / open**
- Real Xero untested; granular scope names unverified (configurable).

**Next:** owner sets up a Xero app and repairs the spreadsheet (v6); then Phase 11.

---

## 2026-12-21 — Phase 9: dashboard and user experience

**Done**
- Backend: `services/finance/overview.py` (overview and attention, tabs read concurrently once; activity from records and approval history). `summary.py` split into `summarise_records` (adds invoiced and collected per currency). Routes `/finance/overview` and `/finance/attention`. Approval filters `approved` and `rejected`. Decision D-032.
- Frontend: Overview rebuilt (four figures, Recent activity, Waiting for you; the checklist hides when done). Sidebar counts (`lib/use-attention.ts`). Approvals filters Waiting / Approved / Rejected / Not applied / History, with the decider shown. Inbox "Needs you" also lists documents to review. Expenses: Receipt column, inline receipt panel (`DocumentPreview`, `ReceiptPreview`). Settings: Permissions table; base currency hint. Integrations: Google account, Accounting software. Phase placeholders removed from navigation.
- Docs: progress (Phase 8 owner tested, Phase 9), decisions, architecture, design system, development.

**Verified**
- 280 backend tests pass (2 new); ruff clean. Frontend typecheck, lint, build.

**Incident (fixed)**
- An inline Python edit used Windows' default encoding (cp1252). The write failed partway and left `expenses-view.tsx` empty. Restored from the last full copy in the session transcript (line numbers checked against reads earlier in the session), then the change was reapplied. One "·" was saved as a lone cp1252 byte in `approvals-view.tsx`; repaired. Every source file was checked as valid UTF-8. Edits now set `encoding="utf-8"`.

**Next:** owner walkthrough; then Phase 10 (accounting software).

---

## 2026-12-21 — Phase 8: communication channels

**Done**
- Backend: `app/channels/` (incoming message, intake rules, Slack/WhatsApp payload parsing, approval notices; all pure), `integrations/` Gmail, Slack and WhatsApp clients plus webhook signatures, `services/channels/` (directory of connections and identities, gateway, message pipeline, Gmail sync and poller, approval notifier and chat decisions, setup, Inbox, webhooks). Migration 0005 (channel_connections, channel_identities, channel_notifications). Schema v5 (Messages columns, Documents.message_id). Routes: channels, messages, webhooks, Gmail/Slack connect. ApprovalService raises submitted/decided events. Decisions D-029–D-031.
- Frontend: Inbox list and message page; Integrations → Channels (Gmail, Slack, WhatsApp); Settings → Your channels; DraftCard moved to `components/copilot/` with `onSaved`.
- Docs: setup guides `docs/setup/gmail.md`, `slack.md`, `whatsapp.md`; architecture, design system, development (env vars, tunnels).

**Verified**
- 278 backend tests pass (21 new, incl. signed webhooks, retries deduplicated, strangers ignored, approvals by Slack buttons and dialog and by WhatsApp template button, delivery receipts, tokens never in the sheet); ruff clean; `alembic check` clean.
- Frontend typecheck, lint, build. Local DB at 0005; servers restarted; health 200, channels API 401 without a session, webhooks 404/403 while unconfigured.
- Stopped an orphaned `next start` (my own, from the Phase 7 restart) that kept port 3000.

**Not verified / open**
- Real Slack, Meta and Gmail APIs untested (needs the owner's app credentials and a tunnel).

**Next:** owner repairs the spreadsheet (v5), connects Gmail first (no tunnel needed), then Slack and WhatsApp per the setup guides.

---

## 2026-12-21 — Phase 7: approval and workflow engine

**Done**
- Backend: `app/approvals/` (state machine, policy, snapshots + fingerprints, review checks; all pure), `services/approvals/` (service, per-record targets, execution with the backup job `execute_approval`), `services/finance/approval_links.py` (supersede on return to draft / cancel), `/approvals` API. Submit and approve became workflow-only transitions. Schema v4 (Approvals columns). Migration 0004: approval policy on organisations, `invitations`. Team endpoints: invitations, role change, remove/leave; invitations accepted at sign-in. Decisions D-027, D-028.
- Frontend: Approvals list and review page, approval panel on invoice and expense pages, policy-aware Approve button, Settings → Approvals policy and Team management, "Submit for approval" on copilot drafts.
- Fix found on the way: structured spreadsheet cells holding lists of models were written with `str()`; the codec now writes JSON all the way down.

**Verified**
- 257 backend tests pass (38 new); ruff clean. Covered: version pinning, idempotent and interrupted submits, four-eyes and owner-only policies, reject/withdraw, a record edited directly in the sheet (fingerprint), a Sheets outage during execution recovered by the backup job, a crash after the record write (no second write), approvals superseded on return to draft, team rules.
- Frontend typecheck, lint, production build (26 routes). Local DB migrated to 0004; servers restarted; health 200, approvals API 401 without a session, /approvals redirects to login.

**Not verified / open**
- Not yet walked through with the real spreadsheet (needs a Repair for v4) or a second real Google account.

**Next:** owner repairs the spreadsheet, tries submit → approve, invites a teammate. Then Phase 8 (communication channels).

---

## 2026-12-17 — Phase 6: AI finance copilot

**Done**
- Backend: `app/copilot/` (understanding schema, drafts, read-only queries; all pure), `integrations/claude_copilot.py` (understand + answer), `integrations/claude.py` (shared client, refusal fallback, error mapping, now also used by the document reader), `services/copilot.py` (the workflow), `POST /organizations/{id}/copilot`. One Anthropic client is shared by the reader and the copilot. New setting `COPILOT_EFFORT`. Decision D-026.
- Frontend: Copilot section (`/copilot`): conversation, example prompts, draft cards that confirm through the normal finance API (a new contact first when needed), answer tables with per-currency figures.

**Verified**
- Backend: 219 tests pass (46 new: 28 rules, 10 API, 8 adapter); ruff clean. The API tests post every draft to the real finance endpoints, so a draft that the API would reject fails a test.
- Adapter tests run the real SDK against a fake transport: the request carries the schema, adaptive thinking, effort and refusal fallback; refusal, truncation, bad JSON, 401 and 529 map to clear errors. No billed calls were made.
- Frontend: typecheck, lint, production build clean (25 routes).

**Bugs found and fixed**
- `Decimal.normalize()` turned 25000 into "2.5E+4" in draft lines; the tests caught it, and amounts now go out in plain notation.
- The overview answer had no figures, because they were built but not returned. They are now the whole answer, with no duplicate table.

**Not verified / open**
- No real copilot call has been made yet, so quality on real phrasing is unmeasured.

**Next:** the owner tries the copilot with real instructions and questions. Then Phase 7 (approval and workflow engine).

---

## 2026-12-17 — Phase 5: documents, background jobs, AI reading

**Done**
- Backend: `app/documents/` (upload checks, extraction schema, validation, proposals — pure), `app/jobs/` (durable queue + worker), `integrations/claude_reader.py` (Claude, structured outputs), Drive upload/download/search/trash, `services/documents/` (upload, list, detail with review and proposal, reprocess, archive, link; job processor), `runtime.py` shared by API and `app/worker.py`. Expenses and invoices accept `document_id`. Schema v3, migration 0003. Decisions D-023 to D-025.
- Frontend: Documents section (upload, list, live status), document review page, forms pre-filled from documents, source-document links on records. `/documents` protected by the proxy.
- docker-compose: separate `worker` service; API runs with `JOBS_IN_PROCESS=false` there.

**Verified**
- Backend: 173 tests pass (43 new); ruff clean. Mutation checks: disabling the lost-upload recovery fails its test; removing the arithmetic checks fails the rules tests (both restored).
- Frontend: typecheck, lint, production build clean (24 routes).
- Local DB migrated to 0003; servers restarted; worker starts with the API; documents API answers 401 without a session; `/documents` redirects to login.

**Bugs found and fixed**
- Review issues appended after the result was rebuilt were dropped (uncertain-field flags); restructured so all checks share one list.
- Worker could miss a wake-up between an empty claim and going to sleep; the event is now cleared before claiming.
- PDF preview: a `sandbox` CSP would have blocked Chrome's PDF viewer; removed (content type is sniffed on upload and sent with `nosniff`).

**Not verified / open**
- No Anthropic key here, so no real model call; the reader is covered only through a fake. First real documents will show how good the prompt is.
- Owner's spreadsheet is schema v2: needs Integrations → Repair once (adds three Documents columns).

**Next:** owner sets `ANTHROPIC_API_KEY`, repairs, restarts, and uploads a few real bills and receipts. Then Phase 6 (AI finance copilot).

---

## 2026-12-17 — Phase 4: customers, vendors, invoices, expenses

**Done**
- Backend: pure finance rules (`app/finance/`), finance services (`app/services/finance/`), routes for contacts, invoices, expenses, summary and reference data. Storage gained `create_many`, `delete_many`, `existing`, re-entrant locks and schema v2. Decisions D-018 to D-022.
- Frontend: contacts, invoices and expenses screens (list, create, edit, detail, actions), exact live totals, duplicate warnings, overview figures, checklist from real data.

**Verified**
- Backend: 130 tests pass; ruff clean. Mutation check: making `delete_many` reuse stale row positions on retry makes the ambiguous-delete test fail (then restored).
- Frontend: typecheck, lint, production build clean. The BigInt preview matches the backend's rounding on the same cases as the backend tests (half-up, JPY, KWD, negatives).
- Servers restarted on the new code; new endpoints answer; finance pages redirect to login without a session.

**Bugs found and fixed**
- `row_hash` covered columns by position, so adding a column would have flagged every existing row as hand-edited. Fixed before any real records existed (D-022).
- Child tasks inherited lock ownership through the copied context (caught by a test); ownership is now keyed by task.
- A "has payments" cancel check was unreachable (a payment already moves an invoice out of cancellable states); removed.
- Production build: the session provider read the pathname outside Suspense on dynamic routes; wrapped.
- TypeScript target raised from ES2017 to ES2022 (Next 16 browsers all support it) so BigInt literals type-check; a stale `tsbuildinfo` hid the change at first.

**Not verified / open**
- The owner's real spreadsheet is schema v1: the first finance request will ask for a repair (Integrations → Repair). Nothing is lost; it adds columns.
- No screenshots of signed-in screens. No Postgres or Docker run yet.

**Next:** owner repairs the spreadsheet and tries the flows. Then Phase 5: document upload, Drive storage, receipt linking.

---

## 2026-12-17 — Phase 3: Google Sheets storage engine; Roboto

**Done**
- Backend: Google REST layer (retries, token cache and refresh, typed errors), Drive client, sheet schema and codec, `SheetsRepository`, create-or-repair provisioner, write locks, idempotency store (migration `0002`), audit appends, integrity check, spreadsheet service and API. Decisions D-013 to D-016.
- Frontend: spreadsheet panel on Integrations, onboarding step 3, checklist item, `google_reauth_required` handling. Typeface switched to Roboto (D-017).
- Tests: an in-memory fake of the Sheets and Drive REST APIs with fault injection, used by provisioning, repository and Google-client tests.

**Verified**
- Backend: 87 tests pass; ruff clean. Checked that the duplicate-append test fails when the find-before-retry guard is removed, then restored it.
- Frontend: typecheck, lint, production build clean. Login page screenshot with Roboto.
- Local database migrated to `0002`; servers restarted on the new code; spreadsheet endpoints answer (401 without a session).

**Bugs found and fixed:** the repository's `list` method shadowed the builtin inside the class body (type alias added); log `extra` used the reserved key `message`; repair planning crashed on a brand-new spreadsheet with no `_Meta` values.

**Not verified / open**
- No real spreadsheet created yet: the owner should create it from Integrations (LedgerPilot only writes to their Drive when they ask).
- Postgres advisory lock untested (no Postgres locally); Docker images still not built.
- Signed-in pages not screenshotted (needs the owner's session).

**Next:** owner creates the spreadsheet and checks it. Then Phase 4 — customers, vendors, invoices, expenses on top of `SheetsRepository`.

---

## 2026-12-17 — Phase 2: Google sign-in and organisations

**Done**
- Google Cloud setup guide written ([setup/google-cloud.md](setup/google-cloud.md)); owner completed it.
- Platform database (D-009): `users`, `user_sessions`, `google_credentials`, `organizations`, `memberships`; Alembic migration; UTC-safe datetimes; optimistic locking on organisations.
- Backend OAuth (D-011): sign-in and Drive grant, PKCE, signed state cookie, ID-token verification, same-account/scope checks, encrypted refresh tokens, revoke on disconnect.
- Sessions (D-010, supersedes D-007): hashed server-side sessions in an HTTP-only cookie; Origin check middleware.
- Organisations API with roles (D-012).
- App now starts via `uvicorn app.main:create_app --factory`, so importing it never reads config.
- Frontend: login, onboarding, settings, integrations, session provider, route-protection proxy, setup checklist, form/alert/loading primitives.

**Verified**
- Frontend: `npm run typecheck`, `npm run lint`, `npm run build` clean (12 routes + proxy).
- `docker compose config` valid (base + dev) with Postgres and migrate job.

- Backend: 50 tests pass (auth flow, Drive grant, organisations, roles, CSRF, crypto, Google client, migrations match models); ruff clean.
- Real config: keys generated into `backend/.env`, `alembic upgrade head` on local SQLite, readiness OK, Google accepts the authorization request, `/dashboard` without a session redirects to `/login`, cross-origin writes rejected.

**Bug found and fixed:** list settings (`CORS_ORIGINS`, `TOKEN_ENCRYPTION_KEYS`) failed to load from `.env` because pydantic-settings expects JSON for lists; fixed with `NoDecode` and covered by a test that loads from an env file. The earlier tests passed values directly and missed it.

**Not verified / open**
- A real sign-in with a Google account (needs a human at the consent screen).
- Docker images still not built.

**Next:** owner signs in end to end (sign in → create organisation → connect Drive). Then Phase 3 (spreadsheet provisioning).

---

## 2026-12-17 — Phase 1: project foundation

**Done**
- Backend (`backend/`): FastAPI app factory, settings from env, structured logging with request IDs, centralised error envelope, liveness/readiness endpoints, CORS, `Repository` protocol with optimistic versioning + in-memory implementation, `HealthService` with pluggable readiness checks.
- Frontend (`frontend/`): Next.js 16.5 + Tailwind 4; design tokens (black/orange, Special Elite, square corners); app shell with sidebar for all 8 sections; dashboard overview; sign-in page (Google button disabled until Phase 2); 404; UI primitives; typed API client; live API status indicator.
- Docker: multi-stage Dockerfiles (`dev` / `prod` targets, non-root, healthcheck), `docker-compose.yml` + `docker-compose.dev.yml`.
- Docs: index and process, progress tracker, decision log (D-001…D-008), architecture, design system, development guide.
- Removed scaffold boilerplate (sample SVGs, default page, per-folder `.gitignore`; one root `.gitignore`).

**Verified**
- `uv run pytest` — 10 passed. `ruff check` and `ruff format --check` clean.
- `npm run typecheck`, `npm run lint`, `npm run build` — clean; all 11 routes prerender.
- `docker compose config` valid for base and dev override.
- Ran both servers together: `/` redirects to `/dashboard`; CORS headers correct; the sidebar API indicator shows the backend live. Screenshots checked at 1440px and 600px.
- Fixed: on narrow screens the horizontal nav widened the page (flex `min-width` issue); added `min-w-0`. Not checked below 500px (headless browser limit).

**Not verified / open**
- Docker images not built: Docker Desktop was not running.
- Not yet a git repository; no GitHub remote; no CI.

**Next:** Phase 2 — Google OAuth and organisations. Needs a Google Cloud project with OAuth client credentials from the owner.
