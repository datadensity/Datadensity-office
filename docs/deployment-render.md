# Deployment on Render (free, no card, no domain)

LedgerPilot runs as **one free Render web service** from [`render.yaml`](../render.yaml), with the database on **Supabase's free plan** (D-042). Neither asks for a card, and no domain is needed. Render deploys from GitHub (`main`) after CI passes.

```text
 browser ──► https://ledgerpilot.onrender.com        one container (deploy/render/Dockerfile)
               Next.js on $PORT ── /api/v1/* ──► API on 127.0.0.1:8000, with background jobs
                                                    └──► Supabase Postgres (session pooler)
 cron-job.org ── every 10 min ──► /api/v1/health     keeps the free service awake
```

The browser only ever talks to one address, so the sign-in cookie works on `onrender.com`. The web app forwards `/api/v1/*` to the API in the same container (`frontend/src/app/api/v1/[...path]/route.ts`).

## 1. Supabase (the database)

1. supabase.com → sign in with GitHub → **New project**. Choose a name and a strong database password (keep it). Region: **West EU (Ireland)**, `eu-west-1`, close to Render's Frankfurt region. Plan: Free.
2. When it is ready, click **Connect** (top bar). Under **Session pooler**, copy the URI. It looks like
   `postgresql://postgres.<ref>:[YOUR-PASSWORD]@aws-0-eu-west-1.pooler.supabase.com:5432/postgres`.
   Put your password in place of `[YOUR-PASSWORD]`.
   - Use the **session** pooler (port 5432). The direct connection is IPv6-only, and Render can't reach it. The transaction pooler (port 6543) breaks the locks that keep spreadsheet writes in order.

## 2. Gather the rest

| What | How |
|---|---|
| Encryption key | On your machine: `cd backend && uv run python -m app.cli keys`. Use the `TOKEN_ENCRYPTION_KEYS` value, and save it in a password manager. (Render generates `SECRET_KEY`.) |
| Google client ID and secret | Your existing Web client (Google Cloud console → Credentials) |
| Anthropic key | platform.claude.com → API keys (reading documents and the copilot) |

## 3. Render

1. render.com → sign in with GitHub → **New → Blueprint** → choose `LedgerPilot`. It shows one free web service, `ledgerpilot`, in Frankfurt.
2. Enter the values it asks for: `DATABASE_URL` (the Supabase URI), `TOKEN_ENCRYPTION_KEYS`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `ANTHROPIC_API_KEY`. Leave `SENTRY_DSN` empty unless you use Sentry.
3. **Apply.** The first build takes 5–10 minutes. The container runs the migrations, then starts the API and the web app.
4. Note the address Render shows, e.g. `https://ledgerpilot.onrender.com`. It may carry a suffix. The app reads it from Render on its own; there is nothing to set.

If Render still asks for a card for the Blueprint, use **New → Web Service** instead:
1. Pick the repository, language **Docker**, Dockerfile path `./deploy/render/Dockerfile`, instance type **Free**.
2. Add the same environment variables, plus `ENVIRONMENT=production`, `JOBS_IN_PROCESS=true`, `GMAIL_ENABLED=false`, `LOG_JSON=true`, and a `SECRET_KEY` of your own (from `app.cli keys`).

## 4. Google sign-in

Google Cloud console → Credentials → your Web client → **Authorised redirect URIs** → add

```
https://<your Render address>/api/v1/auth/google/callback
```

While the consent screen is in **Testing**, only listed test users can sign in, and Google ends their Drive access after 7 days, so they reconnect Drive weekly. To avoid that, **publish** the consent screen: the scopes (`openid email profile drive.file`) are non-sensitive, so it needs no review.

## 5. Keep it awake

Free Render services sleep after 15 minutes without requests. Then background jobs stop (backups, checks, Xero sync), and the next visit waits about a minute.

cron-job.org → sign up (free, no card) → **Create cronjob**:
- URL `https://<your Render address>/api/v1/health`;
- every **10 minutes**.

One service awake all month uses about 744 of the 750 free hours Render gives each account. Don't run a second free service in the same Render account.

## 6. Check

1. `https://<address>/api/v1/health/ready` → `"status":"ok"` with `database` ok.
2. Open the address, sign in with Google, create the organisation, connect Drive. Then do the rehearsal in [launch.md](launch.md#go-live-steps).

If sign-in comes back to the login page, the Google redirect URI doesn't match the address in the browser.

## Day to day

| Task | How |
|---|---|
| Deploy | Push to `main`; Render deploys after CI passes (a few minutes of downtime on the free plan) |
| Roll back | Render → service → **Events** → an earlier deploy → **Rollback** |
| Logs | Render → **Logs** (JSON from the API; `api forward failed` lines from the web app) |
| Pilot numbers, feedback | No shell on the free plan. Run them on your machine against Supabase: `cd backend && DATABASE_URL='<Supabase URI>' uv run python -m app.cli pilot-report` (and `feedback`) |
| Database | Supabase → **Table editor** / **SQL editor** |

## Limits of the free setup

- **Memory:** 512 MB. The container uses about 200 MB when idle. Very large documents processed at the same moment could hit the limit, and Render then restarts the service.
- **Database:** 500 MB on Supabase Free, and no automatic backups there. The data is accounts, sessions, tokens and jobs; business records are in the customers' Sheets. Export it monthly: Supabase → **Database → Backups**, or `pg_dump '<Supabase URI>' -Fc -f ledgerpilot.dump` from your machine. Supabase pauses projects after a week without activity; the pinger prevents that.
- **One instance:** rate limits are counted in memory, which is exact for one instance. Deploys and restarts interrupt for a minute or two.
- **Build minutes:** Render's free build allowance covers dozens of deploys a month.

## Upgrading later

- **Paid Render plan:** change `plan: free` to a paid plan in `render.yaml`. The pinger can then go.
- **Your own domain:** add it under the service's **Custom Domains**, set `APP_URL` to it, and add its Google redirect URI.
- **Separate services** (API, workers, managed Postgres and Redis on Render): see D-041 in [decisions.md](decisions.md) for the two-service setup, and [deployment.md](deployment.md) for one server.
