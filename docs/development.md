# Development

## Prerequisites

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Node.js 24+ and npm
- Docker Desktop (for the container workflow)

## Run locally (fastest loop)

```bash
# Backend — http://localhost:8000  (API docs: /docs)
cd backend
cp .env.example .env               # then fill in GOOGLE_* (docs/setup.md, A2)
uv run python -m app.cli keys      # prints SECRET_KEY and TOKEN_ENCRYPTION_KEYS; paste into .env
uv sync
uv run alembic upgrade head        # create/upgrade the local SQLite database
uv run uvicorn app.main:create_app --factory --reload

# Frontend — http://localhost:3000
cd frontend
cp .env.example .env.local
npm install
npm run dev
```

## Run with Docker

```bash
# Production-like images
docker compose up --build

# Hot reload, source mounted into the containers
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

`backend/.env` is loaded if present (it must contain the secrets and Google credentials). Compose adds Postgres and a one-off `migrate` job that runs before the API starts; `DATABASE_URL` is set by compose. `NEXT_PUBLIC_API_URL`, `CORS_ORIGINS`, `FRONTEND_URL` and `POSTGRES_PASSWORD` can be overridden from the shell or a root `.env`.

## Database migrations

```bash
uv run alembic upgrade head                                 # apply
uv run alembic revision --autogenerate -m "add thing"       # after changing app/db/models.py
uv run alembic downgrade -1                                 # undo the last one
```

Business-record columns live in the spreadsheet, not in migrations: after a schema bump (now v6) the owner presses **Repair spreadsheet** in Integrations once.

In production the container runs `alembic upgrade head` at start (`deploy/render/start.sh`); the local Docker stack uses its one-off `migrate` service.

## Checks (run before marking a task done)

| Where | Command |
|---|---|
| backend | `uv run pytest` (what is covered: [testing.md](testing.md)). Against Postgres: set `TEST_DATABASE_URL` |
| backend | `uv run ruff check .` and `uv run ruff format --check .` |
| frontend | `npm run typecheck` |
| frontend | `npm run lint` |
| frontend | `npm run build` |
| frontend | `npm run e2e` (browser flows, D-054; first time: `npx playwright install chromium`) |

On Windows, any script that edits source files must read and write UTF-8 explicitly (Python: `encoding="utf-8"` or `PYTHONUTF8=1`). The default code page is cp1252, which corrupts characters such as "·" and "■" and can leave a file empty when a write fails.

## Environment variables

### Backend (`backend/.env`)

| Variable | Default | Notes |
|---|---|---|
| `ENVIRONMENT` | `development` | `development`, `test` or `production`. Production disables `/docs`. |
| `LOG_LEVEL` | `INFO` | |
| `LOG_JSON` | `false` | `true` in production. |
| `CORS_ORIGINS` | `http://localhost:3000` | Comma-separated. Also the allow-list for the Origin check on writes. |
| `APP_URL` | unset (Render: `RENDER_EXTERNAL_URL`) | One public address for the app and the API when the app forwards `/api/v1` (D-041, D-042). Sets `FRONTEND_URL`, `CORS_ORIGINS`, `PUBLIC_API_URL` and `GOOGLE_REDIRECT_URI` unless they are set. |
| `FRONTEND_URL` | `http://localhost:3000` | Where OAuth callbacks send the browser. |
| `DATABASE_URL` | `sqlite+aiosqlite:///./ledgerpilot.db` | Postgres: `postgresql+asyncpg://user:pass@host:5432/db`. Plain `postgresql://` or `postgres://` URLs (Render) are switched to asyncpg, and `sslmode` becomes `ssl`. |
| `SECRET_KEY` | — (required) | Signs the OAuth state cookie. `uv run python -m app.cli keys`. |
| `TOKEN_ENCRYPTION_KEYS` | — (required) | Fernet keys, comma-separated. First encrypts, all decrypt. Rotate by prepending a new key; remove the old one only after re-encrypting. |
| `SESSION_TTL_DAYS` | `14` | |
| `SESSION_IDLE_HOURS` | `72` | A session unused this long ends sooner than `SESSION_TTL_DAYS`. |
| `COOKIE_DOMAIN` | unset | Only if the app and the API are on two subdomains of one domain (e.g. `.example.com`). Unset with one origin (D-041). |
| `COOKIE_SECURE` | true in production | |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | — (required) | [setup.md](setup.md) A2 (local), B1 (production) |
| `GOOGLE_REDIRECT_URI` | `http://localhost:8000/api/v1/auth/google/callback` | Must exactly match the Google client. |
| `ANTHROPIC_API_KEY` | unset | Reads uploaded documents (D-024). Create one at platform.claude.com → API keys, or leave unset and run `ant auth login`. Without either, documents fail with "AI service is not configured". |
| `AI_MODEL` | `claude-opus-5-5` | |
| `AI_EFFORT` | `high` | `low` … `max`: depth (and cost) of each document read. |
| `COPILOT_EFFORT` | `medium` | `low` … `max`: depth of the copilot's reading of each message (a person is waiting). Answers to questions are phrased at `low`. |
| `MAX_UPLOAD_MB` | `10` | PDFs; photos are capped at 5 MB by the AI API. |
| `JOBS_IN_PROCESS` | `true` | `false`: run `uv run python -m app.worker` separately (Postgres needed for more than one process). |
| `JOB_POLL_SECONDS` | `2` | How often an idle worker checks for due jobs (new jobs wake it immediately in-process). |
| `PUBLIC_API_URL` | `http://localhost:8000` | This API's public HTTPS address (derived from `APP_URL` in production). Slack's and Xero's redirect URLs and the webhook addresses shown in Integrations are built from it. |
| `GMAIL_ENABLED` | `true` | Gmail uses the Google client above (scope `gmail.readonly`, restricted: [setup.md](setup.md) B10). |
| `MAIL_MEMORY_ENABLED` | `true` | The company memory (D-056, D-058). |
| `VOYAGE_API_KEY` / `VOYAGE_MODEL` | unset / `voyage-4-lite` | Search by meaning; without a key, by words. |
| `MEMORY_HISTORY_YEARS` | `3` | How far back past email and Slack messages are brought in; `0` = everything. |
| `MEMORY_MAX_MB` | `350` | Imports of the past pause at this size; new items are always kept. |
| `GMAIL_POLL_MINUTES` | `5` | How often connected mailboxes are checked (also on "Check now"). |
| `SLACK_CLIENT_ID` / `SLACK_CLIENT_SECRET` / `SLACK_SIGNING_SECRET` | unset | Slack is available once all three are set. [setup.md](setup.md) B7 |
| `WHATSAPP_APP_SECRET` / `WHATSAPP_VERIFY_TOKEN` | unset | WhatsApp is available once both are set. Per-organisation number and token are entered in Integrations. [setup.md](setup.md) B8 |
| `WHATSAPP_GRAPH_VERSION` | `v23.0` | Meta Graph API version. |
| `XERO_CLIENT_ID` / `XERO_CLIENT_SECRET` | unset | Xero is available once both are set. Redirect URI `{PUBLIC_API_URL}/api/v1/integrations/xero/callback`. [setup.md](setup.md) A4, B9 |
| `XERO_SCOPES` | `openid profile email offline_access accounting.invoices accounting.contacts accounting.settings.read` | Space-separated; must include `offline_access`. |
| `ACCOUNTING_POLL_MINUTES` | `15` | How often connected organisations are synced in the background (also after approvals and on "Sync now"). |
| `RATE_LIMITS_ENABLED` | `true` | Limits on sign-in, copilot, uploads, provisioning, backups, restores and feedback (D-034). |
| `REDIS_URL` | unset | e.g. `redis://redis:6379/0`. Shares rate-limit counts across API instances (D-038); unset counts per process. Set by the local `docker-compose.yml`. |
| `SENTRY_DSN` | unset | Error monitoring for the API and worker; no bodies, cookies, headers or user data are sent (D-035). |
| `SENTRY_TRACES_SAMPLE_RATE` | `0.0` | Share of requests traced in Sentry. |
| `FORWARDED_ALLOW_IPS` | `*` in the image | Read by uvicorn: which proxies may set `X-Forwarded-*`. Set it to the load balancer's address when the API is reachable other than through it; client IPs feed the sign-in rate limit. |

### Frontend (`frontend/.env.local`)

| Variable | Default | Notes |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000/api/v1` (Docker image: `/api/v1`) | Inlined at build time. A relative value makes the app forward `/api/v1/*` to the API (`src/app/api/v1/[...path]/route.ts`). |
| `API_INTERNAL_URL` / `API_INTERNAL_HOSTPORT` | `http://localhost:8000` | Server-side, read at run time: where the app forwards `/api/v1/*`. Render sets `API_INTERNAL_HOSTPORT`. |

## Maintenance commands

| Command | What it does |
|---|---|
| `uv run python -m app.cli keys` | Prints a new `SECRET_KEY` and Fernet key. |
| `uv run python -m app.cli reencrypt` | Re-encrypts every stored token with the first key in `TOKEN_ENCRYPTION_KEYS`. Run after prepending a new key, before removing the old one. |
| `uv run python -m app.cli feedback [days]` | Feedback sent from the app (default 30 days), newest first. |
| `uv run python -m app.cli pilot-report [days]` | Organisations, active people, background work and feedback (default 7 days). |

Backups, the daily spreadsheet check and housekeeping run on their own (in the worker). Procedures for failures, restores and leaks are in [operations.md](operations.md).

## Webhooks locally

Slack and Meta call the API over the internet, so locally they need a tunnel to port 8000 (`cloudflared tunnel --url http://localhost:8000` or `ngrok http 8000`). Put the tunnel's HTTPS address in `PUBLIC_API_URL`, restart the backend, and use the addresses listed under Integrations → Channels. Free tunnels change address on restart. Simpler: set Slack and WhatsApp up on production only ([setup.md](setup.md) B7, B8). Gmail needs no tunnel (it is polled).

Every webhook is checked against its signature (Slack signing secret, Meta app secret) before it is read, so a forged request gets 401. Tests sign their requests the same way (`tests/test_channels_api.py`).

## Production

One free Render service from [`render.yaml`](../render.yaml) and [`deploy/render/`](../deploy/render/): the web app and the API in one container, the app forwarding `/api/v1` to the API on localhost (D-041, D-042), with Postgres on Supabase Free. Setup and day-to-day running: [setup.md](setup.md) Part B.

- The container's `start.sh` runs the migrations, then the API (`127.0.0.1:8000`, jobs in-process) and Next.js (`$PORT`); if either stops, the container stops and Render restarts it.
- Readiness probe: `/api/v1/health/ready` (database, and Redis if set).
- Secrets live in Render's environment variables, never in the image or in Google Sheets.
- The separate `backend/` and `frontend/` images (used by the local Docker stack and built in CI) still work for a setup with several instances: set `REDIS_URL` and run `python -m app.worker` separately.
