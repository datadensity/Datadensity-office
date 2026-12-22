# Deployment on Render

Everything runs on Render, from [`render.yaml`](../render.yaml), and no domain is needed (D-041). Render deploys from GitHub (`main`) after CI passes. The one-server alternative is [deployment.md](deployment.md).

```text
 browser ──► https://ledgerpilot-app.onrender.com        (Next.js)
                │ /api/v1/*  forwarded over Render's private network
                ▼
             ledgerpilot-api   (API + background jobs) ──► ledgerpilot-db (Postgres 17)
                                                       └─► ledgerpilot-redis (Key Value, rate limits)
```

**Why the app forwards the API.** Browsers treat `ledgerpilot-app.onrender.com` and `ledgerpilot-api.onrender.com` as different sites, so a sign-in cookie can't be shared between them. Instead, the browser only talks to the app: `src/app/api/v1/[...path]/route.ts` passes each `/api/v1/*` request to the API and returns its answer, redirects and cookies included. The API's own `onrender.com` address still works for health checks.

## 1. Gather

| What | How |
|---|---|
| Encryption key | On your machine: `cd backend && uv run python -m app.cli keys`. Use the `TOKEN_ENCRYPTION_KEYS` value, and save it in a password manager. (Render generates `SECRET_KEY`.) |
| Anthropic key | platform.claude.com → API keys, with a monthly spend limit |
| Google OAuth client | Your existing Web client is fine. You add the Render redirect URI in step 3 |
| Sentry DSN (optional) | sentry.io → a Python project |

## 2. Create the services

1. Render → **New → Blueprint** → connect GitHub → `LedgerPilot`. Render lists `ledgerpilot-app`, `ledgerpilot-api`, `ledgerpilot-db` and `ledgerpilot-redis`, all in Singapore.
2. Enter the values it asks for:

   | Variable | Value |
   |---|---|
   | `APP_URL` | `https://ledgerpilot-app.onrender.com`. If Render adds a suffix to the name, fix it in step 4. |
   | `TOKEN_ENCRYPTION_KEYS` | the key from step 1 |
   | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | from your Google client |
   | `ANTHROPIC_API_KEY` | your key |
   | `SENTRY_DSN` | the DSN, or empty |

3. **Apply.** Render creates the database and Redis and builds both images (about 5 minutes). It runs the migrations, then starts the API and the app.

**Plans:** the web services and the database have no plan set, so Render uses its smallest paid instances. Free web services sleep when idle, which stops Gmail polling, backups and Xero sync and makes webhooks time out. Free databases expire. Key Value uses the free plan. Check the prices shown before applying.

## 3. Google sign-in

Google Cloud console → Credentials → your Web client → **Authorised redirect URIs** → add

```
https://ledgerpilot-app.onrender.com/api/v1/auth/google/callback
```

using the app's real address. Sign-in, Drive and Gmail all use this one URI.

While the consent screen is in **Testing**, only the test users you list can sign in. Google also ends their Drive access after 7 days, so they have to reconnect. For the pilot, **publish** the consent screen. The scopes (`openid email profile drive.file`) are non-sensitive, so it needs no review. Google may ask for a home page and privacy policy on the app's address.

## 4. Check

1. Open each service's address in the dashboard. If `ledgerpilot-app` got a different address than you entered, set `APP_URL` on `ledgerpilot-api` (**Environment**) to the real one, save (it redeploys), and fix the Google redirect URI to match.
2. `https://<app address>/api/v1/health/ready` should show `ok` for `database` and `redis`. That request goes through the app to the API.
3. Open the app, sign in with Google, create the organisation and connect Drive. Then do the rehearsal in [launch.md](launch.md#go-live-steps).

If sign-in returns to the login page, `APP_URL` doesn't match the address in the browser.

## Day to day

| Task | Where |
|---|---|
| Deploy | Push to `main`. Both services deploy after CI passes. |
| Roll back | Service → **Events** → an earlier deploy → **Rollback**. Migrations are additive, so the previous API runs on the newer schema. |
| Logs | `ledgerpilot-api` → **Logs** (JSON, search by `request_id`); `ledgerpilot-app` → **Logs** (forwarding errors are logged as `api forward failed`) |
| Pilot numbers, feedback | `ledgerpilot-api` → **Shell**: `python -m app.cli pilot-report`, `python -m app.cli feedback` |
| Integrations | Add `SLACK_*`, `WHATSAPP_*`, `XERO_*` to `ledgerpilot-api` → **Environment**. Their addresses use the app's address: `https://<app address>/api/v1/...` ([deployment.md §4](deployment.md#4-providers-production-clients) lists the paths). |
| Uptime | An external monitor on `https://<app address>/api/v1/health`, `/api/v1/health/jobs` and `/login` |

## Backups

- **Database:** paid Render Postgres is backed up automatically. Dashboard → `ledgerpilot-db` → **Recovery** restores to a point in time, into a new database. To use the new database, link it as `DATABASE_URL` on `ledgerpilot-api` and redeploy. Monthly, also export a logical backup from that page.
- **Spreadsheets:** weekly Drive copies per organisation, in the app.
- **Encryption key:** in your password manager. Without it a restored database can't decrypt anyone's Google, Slack or Xero tokens.

## Later

- **Your own domain:** add it to `ledgerpilot-app` (**Settings → Custom Domains**), set `APP_URL` to it, and update the Google redirect URI. Nothing else changes.
- **Separate workers:** add a `type: worker` service with `dockerCommand: python -m app.worker`. Copy `SECRET_KEY` with `fromService … envVarKey`, enter `TOKEN_ENCRYPTION_KEYS` again, and set `JOBS_IN_PROCESS=false` on the API.
