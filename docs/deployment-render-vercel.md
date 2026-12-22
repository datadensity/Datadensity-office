# Deployment on Render and Vercel

The production setup (D-040):
- the frontend on **Vercel**;
- the API, background jobs, Postgres and Redis on **Render**, from [`render.yaml`](../render.yaml).

Both deploy from GitHub (`main`), and Render waits for CI to pass. The one-server alternative is [deployment.md](deployment.md).

```text
 browser ──► app.DOMAIN (Vercel, Next.js)
    │
    └─────► api.DOMAIN (Render web service: API + jobs) ──► Render Postgres
                                                        └─► Render Key Value (rate limits)
```

**You need a domain.** The sign-in cookie must be shared by the app and the API, which only works when both are subdomains of one domain you own (`COOKIE_DOMAIN=.DOMAIN`). The default `*.vercel.app` and `*.onrender.com` addresses are different sites to a browser. Sign-in would loop back to the login page there, and Vercel preview deployments can't sign in for the same reason.

## 1. Before you start

Gather these. Put the secrets straight into the dashboards, never into git.

| What | How |
|---|---|
| Domain | Any registrar; you will add two DNS records |
| Encryption key | On your machine: `cd backend && uv run python -m app.cli keys`. Use the `TOKEN_ENCRYPTION_KEYS` value, and save it in a password manager too. (Render generates `SECRET_KEY` itself.) |
| Production Google OAuth client | Google Cloud console → Credentials → new **Web** client, redirect URI `https://api.DOMAIN/api/v1/auth/google/callback`. Consent screen: home page `https://app.DOMAIN`, authorised domain `DOMAIN`, privacy policy URL, then **Publish**. Scopes `openid email profile drive.file` need no verification; Gmail does (it stays off). |
| Anthropic key | platform.claude.com → API keys, with a monthly spend limit |
| Sentry DSN (recommended) | sentry.io → new Python project |

## 2. Render: API, database and Redis

1. Render dashboard → **New → Blueprint** → connect GitHub → choose the repository. Render reads `render.yaml` and lists `ledgerpilot-api`, `ledgerpilot-db` and `ledgerpilot-redis` (all in Singapore).
2. Fill in the values it asks for:

   | Variable | Value |
   |---|---|
   | `TOKEN_ENCRYPTION_KEYS` | the key from step 1 |
   | `FRONTEND_URL`, `CORS_ORIGINS` | `https://app.DOMAIN` |
   | `PUBLIC_API_URL` | `https://api.DOMAIN` |
   | `COOKIE_DOMAIN` | `.DOMAIN` (with the leading dot) |
   | `GOOGLE_REDIRECT_URI` | `https://api.DOMAIN/api/v1/auth/google/callback` |
   | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | the production client |
   | `ANTHROPIC_API_KEY` | the production key |
   | `SENTRY_DSN` | the DSN, or leave empty |

3. **Apply.** Render creates the database and Redis, builds `backend/Dockerfile`, runs `alembic upgrade head` (the pre-deploy command), then starts the API. The first build takes about 5 minutes.
4. Check `https://ledgerpilot-api.onrender.com/api/v1/health/ready`. It should show `ok` for `database` and `redis`. Use the address Render shows; the name may carry a suffix.
5. `ledgerpilot-api` → **Settings → Custom Domains** → add `api.DOMAIN`. Render shows the DNS record to create, usually a CNAME to `ledgerpilot-api.onrender.com`. It issues the certificate itself once DNS resolves.

**Plans:** the blueprint leaves the plan out for the web service and the database, so Render uses its smallest paid instances. Free web services sleep when idle, which would stop polling, scheduled backups and webhooks. Free databases expire. Key Value uses the free plan: it only holds rate-limit counters. Check current prices on Render before applying.

## 3. Vercel: the frontend

1. Vercel → **Add New → Project** → import the repository.
2. **Root Directory:** `frontend`. Vercel detects Next.js; keep its build settings.
3. **Environment variable** (Production): `NEXT_PUBLIC_API_URL` = `https://api.DOMAIN/api/v1`. It is built into the bundle and the security policy, so redeploy after changing it.
4. **Deploy.** `frontend/vercel.json` runs server code in Singapore (`sin1`), next to the API.
5. Project → **Settings → Domains** → add `app.DOMAIN` and create the record Vercel shows (usually a CNAME to Vercel's DNS target).

## 4. First sign-in

Open `https://app.DOMAIN`, sign in with Google, create the organisation, connect Drive. Then do the rehearsal in [launch.md](launch.md#go-live-steps). If sign-in returns to the login page, check that `COOKIE_DOMAIN` starts with a dot and that both sites use the same `DOMAIN`.

## Day to day

| Task | Where |
|---|---|
| Deploy | Push to `main`. Vercel deploys at once. Render deploys after CI passes (`autoDeployTrigger: checksPass`). |
| Roll back | Render → service → **Events** → a previous deploy → **Rollback**. Vercel → **Deployments** → **Promote** an earlier one. Migrations are additive, so the previous API runs on the newer schema. |
| Logs | Render → `ledgerpilot-api` → **Logs** (JSON, search by `request_id`); Vercel → **Logs** |
| Pilot numbers and feedback | Render → `ledgerpilot-api` → **Shell**: `python -m app.cli pilot-report`, `python -m app.cli feedback` |
| Integrations | Add `SLACK_*`, `WHATSAPP_*`, `XERO_*` under Render → **Environment**; addresses as in [deployment.md §4](deployment.md#4-providers-production-clients) with `api.DOMAIN` |
| Uptime | An external monitor on `https://api.DOMAIN/api/v1/health`, `/api/v1/health/jobs` and `https://app.DOMAIN/login` |

## Backups

- **Database:** Render Postgres takes automatic backups on paid instances (dashboard → `ledgerpilot-db` → **Recovery**: point-in-time restore into a new database). Monthly, also export a logical backup from that page, or `pg_dump` the external URL after allowing your IP for the export.
- **Spreadsheets:** weekly Drive copies per organisation, in the app.
- **Encryption key:** in your password manager. A database restored without it can't decrypt anyone's Google, Slack or Xero tokens.

After restoring into a new database, point `DATABASE_URL` of `ledgerpilot-api` at it (Environment → edit → link the new database) and redeploy.

## Growing

- **Separate workers:** add a `type: worker` service to `render.yaml` with `dockerCommand: python -m app.worker`. Copy `SECRET_KEY` with `fromService … envVarKey`, enter `TOKEN_ENCRYPTION_KEYS` again, and set `JOBS_IN_PROCESS=false` on the API.
- **More API instances:** raise the instance count. Rate limits (Redis), locks and the job queue (Postgres) are already shared.
