# Production-readiness checklist

What must be true before real businesses use LedgerPilot with their financial data (plan §11 deliverable; Phase 12 deploys; criteria and pilot plan in [launch.md](launch.md)). **Built** items are in the code and tested. **Deploy** items are done once per environment. **Owner** items are done per customer organisation.

## Application (built, Phase 11)

- [x] Every route needs a session, and every organisation route refuses non-members, before anything else runs. Tested over the whole OpenAPI schema: [security.md](security.md)
- [x] Roles and four-eyes approval enforced in services. Nothing is written to the books without a person (D-026, D-028, D-030)
- [x] Request size limits, rate limits on sign-in, AI and heavy routes; security headers on the API and the frontend
- [x] Sessions: hashed, HTTP-only, idle timeout, per-device sign-out, daily purge
- [x] Tokens encrypted at rest, never in Sheets, key rotation command
- [x] Secrets and tokens redacted from logs. Optional error monitoring sends no personal or financial data
- [x] Webhook signatures verified on the raw body. Duplicate deliveries collapse to one job, enforced by the database
- [x] Concurrency: simultaneous creates, competing edits, double approvals, duplicate uploads and deliveries, competing workers ([testing.md](testing.md))
- [x] Idempotent creates (Sheets and Xero) and idempotent job handlers. Exponential backoff. Failed jobs visible and retryable
- [x] Health: liveness, readiness (database), jobs (backlog), all unauthenticated and free of tenant data
- [x] Weekly spreadsheet backups, restore by the owner, `.xlsx` download; daily integrity checks with cross-record rules
- [x] Structured JSON logs with request IDs
- [x] Error screens in the frontend that keep the app usable and show a reference

## Deployment setup (built, Phase 12)

`deploy/` runs all of this on one server ([deployment.md](deployment.md), D-038). Tested end to end on this machine with `DOMAIN=localhost`:
- HTTPS through Caddy, HTTP redirected;
- readiness reports Postgres and Redis;
- rate limits counted in Redis;
- a nightly dump made and restored with the script;
- containers recreated.

- [x] `ENVIRONMENT=production`, `LOG_JSON=true`, addresses, `COOKIE_DOMAIN`, `DATABASE_URL`, `REDIS_URL` derived from `DOMAIN`
- [x] Migrations run in a one-off service before the API and workers start, after a database backup
- [x] Only Caddy is published; the API trusts forwarded headers from it (`FORWARDED_ALLOW_IPS`)
- [x] A separate worker service (scalable); Postgres write locks and job queue shared
- [x] Postgres nightly dumps (14 kept) and a restore script
- [x] Rate limits shared through Redis (no longer per instance)
- [x] Container logs rotated (10 × 20 MB)
- [x] CI: tests on SQLite and Postgres, frontend checks, dependency audit, image builds
- [x] Dependency audit clean (2026-12-22): `pip-audit`, `npm audit --omit=dev`

## Hosted free on Render + Supabase (D-042)

[deployment-render.md](deployment-render.md). Replaces the one-server items below.

- [x] One container with the app and the API (`deploy/render/`): migrations at start, either process stopping ends the container, clean shutdown in about 1 s
- [x] Tested locally in production mode against Postgres: health, jobs, the login page, the Google redirect built from `RENDER_EXTERNAL_URL`, the origin check, about 200 MB of memory
- [x] Supabase and Neon URLs accepted (`sslmode`, `channel_binding`); CI builds the image
- [ ] Supabase project (Ireland, eu-west-1) and its session-pooler URI
- [ ] Render Blueprint (free) applied with the prompted values; readiness `ok`
- [ ] Google redirect URI on the Render address; consent screen published
- [ ] cron-job.org ping every 10 minutes on `/api/v1/health`
- [ ] A monthly database export (Supabase Free has no automatic backups)

## Deploy on one server (each environment)

- [ ] Server created and hardened; DNS for `app.` and `api.` pointing at it (deployment.md §1–2)
- [ ] `deploy/.env` and `deploy/backend.env` filled; `SECRET_KEY` and `TOKEN_ENCRYPTION_KEYS` generated for this environment. The encryption key is also kept in a password manager, away from database backups
- [ ] Production OAuth clients with production redirect URIs:
  - Google: consent screen published. Gmail stays off until CASA is done.
  - Slack, Meta and Xero, if used.
- [ ] `ANTHROPIC_API_KEY` for production, with a spend limit in the Claude Console
- [ ] `./deploy.sh` succeeded; readiness `ok` for database and Redis
- [ ] Uptime monitor on `/api/v1/health`, `/api/v1/health/jobs` and `app./login`, with alerts. `SENTRY_DSN` set
- [ ] Off-server copy of the database dumps (daily) and provider snapshots (weekly)
- [ ] One database test restore done on the server
- [ ] Rehearsal on production ([launch.md](launch.md#go-live-steps))

## Owner (each organisation)

- [ ] Google Drive connected by the owner. Spreadsheet created and **Ready**
- [ ] Weekly backups on (the default). A first manual backup made. An `.xlsx` downloaded monthly for a copy outside Google
- [ ] Approval policy chosen (Settings → Approvals). A second approver for teams that want four eyes
- [ ] Team invited with the least role they need (member unless they manage)
- [ ] Accounting: Xero connected, accounts and tax rates checked, `sync_from` set, sync on

## Known limits for the pilot

Google Sheets is the store of record for the MVP. It has no unique constraints, no indexed queries, no joins and no multi-record transactions. LedgerPilot makes up for this in code:
- a per-organisation write lock;
- optimistic versions;
- line sets written before headers (D-018);
- idempotency keys;
- row hashes and integrity checks.

All storage goes through the `Repository` protocol (`app/storage/base.py`), so PostgreSQL can replace Sheets for business records without rewriting the finance services. Plan for that when an organisation passes roughly 10,000 records or needs more than a few writes per second.
