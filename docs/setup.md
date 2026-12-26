# Setup: credentials, local and production

Every account and key Datadensity office needs, created from scratch, in order. Part A sets up your own machine; Part B sets up production on Render. Do Part A first and work through the manual checklist in [testing.md](testing.md#manual-checklist) before Part B: problems are much easier to fix locally.

> Consoles rename their menus from time to time. If a label below doesn't match, use the console's search bar.

**Rules for every secret**
- Secrets go only in `backend/.env` (local) or Render's **Environment** tab (production). Never in git, chat, tickets or the frontend.
- Keep a copy of each production secret in a password manager.
- Local and production use **different** credentials. A leak in one doesn't expose the other.
- If a secret leaks, replace it at its provider ([operations.md](operations.md#a-token-or-secret-may-have-leaked)).

---

# Part A: local

| Step | What | Needed for |
|---|---|---|
| A1 | App keys | Everything |
| A2 | Google Cloud project `ledgerpilot-dev` | Sign-in, Sheets, Drive, Gmail |
| A3 | Claude | Reading documents, the copilot |
| A4 | Xero app (optional) | Accounting sync |
| A5 | Start and check | |

Slack and WhatsApp send webhooks, which need a public HTTPS address. Set them up on production (B7, B8) instead of running a tunnel.

## A1. App keys

```bash
cd backend
cp .env.example .env
uv sync
uv run python -m app.cli keys
```

Paste the printed `SECRET_KEY` and `TOKEN_ENCRYPTION_KEYS` into `backend/.env`.

## A2. Google Cloud (`ledgerpilot-dev`)

**Project**
1. console.cloud.google.com → project picker (top left) → **New project** → name `ledgerpilot-dev` → **Create**. Select it in the picker.
2. **APIs & Services → Library** → enable **Google Sheets API**, **Google Drive API** and **Gmail API**.

**Consent screen** (**APIs & Services → OAuth consent screen**, which opens **Google Auth Platform**) → **Get started**
1. App name `Datadensity office (dev)`, support email: yours. Audience: **External**. Contact email: yours. **Create**.
2. **Audience → Test users → Add users:** every Google account that will sign in locally, including the mailbox you will connect to Gmail.
3. **Data access → Add or remove scopes:** `openid`, `.../auth/userinfo.email`, `.../auth/userinfo.profile`, `.../auth/drive.file`, `.../auth/gmail.readonly`, `.../auth/gmail.send` → **Update** → **Save**.

`drive.file` lets Datadensity office touch only the files it created (its spreadsheet and document folder). `gmail.readonly` is a *restricted* scope: fine for test users; see B10 before other companies connect mailboxes. `gmail.send` (sensitive) sends the welcome email to new employees (D-048); a mailbox connected before it was added must be reconnected once in Integrations.

**Client** (**Google Auth Platform → Clients → Create client**)
- Type **Web application**, name `Datadensity office local`.
- **Authorised redirect URIs:** `http://localhost:8000/api/v1/auth/google/callback`
- **Create**, then copy the Client ID and Client secret into `backend/.env`:

```env
GOOGLE_CLIENT_ID=....apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=GOCSPX-...
```

Things to know:
- In **Testing**, Google ends Drive and Gmail access after 7 days; reconnect in Integrations. Only listed test users can sign in ("Access blocked" otherwise).
- `Error 400: redirect_uri_mismatch` means the URI differs from the client's: check the scheme, port, path, and that there is no trailing slash.

## A3. Claude

Either:
- **Sign in once** (no key to create): install the `ant` CLI and run `ant auth login`. The backend picks up that sign-in, or
- **An API key:** platform.claude.com → **API keys** → **Create key** (name `ledgerpilot-dev`) → `ANTHROPIC_API_KEY=...` in `backend/.env`.

Set a monthly spend limit under **Limits**. Each document read is one model call; each copilot message is one or two.

## A4. Xero (optional)

You need a Xero login (a free trial or Xero's demo company works).
1. developer.xero.com/app/manage → **New app** → **Web app**. Company URL `http://localhost:3000`. Redirect URI `http://localhost:8000/api/v1/integrations/xero/callback`.
2. **Configuration → Generate a secret.** Copy both values (the secret is shown once):

```env
XERO_CLIENT_ID=...
XERO_CLIENT_SECRET=...
```

If Xero refuses the connection with "invalid scope", the default scope names don't match your app. Look up the names for invoices, contacts and read-only settings in the app's scope list and set them in `XERO_SCOPES`, space-separated, keeping `openid profile email offline_access`.

## A5. Start and check

```bash
cd backend && uv run alembic upgrade head && uv run uvicorn app.main:create_app --factory --reload
cd frontend && cp .env.example .env.local && npm install && npm run dev
```

Open http://localhost:3000, sign in, then follow the [manual checklist](testing.md#manual-checklist).

---

# Part B: production (Render free + Supabase)

One free Render web service runs the web app and the API in one container ([`render.yaml`](../render.yaml), [`deploy/render/`](../deploy/render/)). The database is Supabase Free. Neither asks for a card, and no domain is needed (D-042).

```text
 browser ──► https://<name>.onrender.com           one container
               Next.js on $PORT ── /api/v1/* ──► API on 127.0.0.1:8000, with background jobs
                                                    └──► Supabase Postgres (session pooler)
 cron-job.org ── every 10 min ──► /api/v1/health   keeps the free service awake
```

| Step | What |
|---|---|
| B1 | Google Cloud project `ledgerpilot-prod` |
| B2 | Claude key for production |
| B3 | Supabase database |
| B4 | App keys for production |
| B5 | Render service |
| B6 | Google redirect URI, keep-awake ping, check |
| B7–B9 | Slack, WhatsApp, Xero (optional) |
| B10 | Before outside companies use it |

## B1. Google Cloud (`ledgerpilot-prod`)

Repeat A2 in a **new** project named `ledgerpilot-prod`, with these differences:
- App name `Datadensity office`.
- Client name `Datadensity office production`. Leave the redirect URIs empty for now: the address is known after B5.
- Test users: you and the first people who will use it.

## B2. Claude

platform.claude.com → **API keys** → **Create key** named `ledgerpilot-prod`. Set a spend limit. Production can't use `ant auth login`; it needs this key.

## B3. Supabase

1. supabase.com → sign in with GitHub → **New project**. Region **West EU (Ireland)**, close to Render's Frankfurt region. Plan **Free**. Choose a strong database password with only letters and numbers (special characters must be URL-encoded later: `!` → `%21`, `@` → `%40`, `#` → `%23`).
2. When it is ready: **Connect** (top bar) → **Session pooler** → copy the URI:
   `postgresql://postgres.<ref>:[YOUR-PASSWORD]@aws-0-eu-west-1.pooler.supabase.com:5432/postgres`
3. Put the password in place of `[YOUR-PASSWORD]`, and keep the result in your password manager. Don't put it in `backend/.env`: local development uses its own database.

Use the **session** pooler (port 5432). The direct connection is IPv6-only, which Render can't reach. The transaction pooler (port 6543) breaks the locks that keep spreadsheet writes in order.

## B4. App keys

`cd backend && uv run python -m app.cli keys`. Keep the `TOKEN_ENCRYPTION_KEYS` value (Render generates `SECRET_KEY` itself). Save it in your password manager: without it, the stored tokens can't be read.

## B5. Render

1. render.com → sign in with GitHub → **New → Blueprint** → your organisation's repository. It shows one free web service, `ledgerpilot`, in Frankfurt.
2. Enter the values it asks for:

| Variable | Value |
|---|---|
| `DATABASE_URL` | The Supabase URI from B3 |
| `TOKEN_ENCRYPTION_KEYS` | From B4 |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | From B1 |
| `ANTHROPIC_API_KEY` | From B2 |
| `VOYAGE_API_KEY` | Recommended: search emails, chats and documents by meaning (dash.voyageai.com → **API keys**; the first 200 million tokens are free). Without it the copilot searches by words |
| `SENTRY_DSN` | Leave empty (optional error tracking, sentry.io) |

3. **Apply.** The first build takes 5–10 minutes. The container runs the database migrations, then starts.
4. Note the address at the top of the service page, e.g. `https://ledgerpilot.onrender.com` (it may have a suffix). The app reads it from Render; there is nothing to set.

If the Blueprint asks for a card, use **New → Web Service** instead: the repository, language **Docker**, Dockerfile path `./deploy/render/Dockerfile`, instance type **Free**. Add the variables above plus `ENVIRONMENT=production`, `JOBS_IN_PROCESS=true`, `LOG_JSON=true` and a `SECRET_KEY` from `app.cli keys`.

## B6. Google redirect, keep-awake ping, check

1. **Google:** `ledgerpilot-prod` → **Google Auth Platform → Clients → Datadensity office production → Authorised redirect URIs → Add URI** → `https://<address>/api/v1/auth/google/callback` → **Save**. It can take a few minutes to apply.
2. **Ping:** cron-job.org → sign up (free) → **Create cronjob** → URL `https://<address>/api/v1/health`, every **10 minutes**. Free Render services sleep after 15 idle minutes; asleep, background jobs stop and webhooks time out.
3. **Check:** `https://<address>/api/v1/health/ready` shows `"status":"ok"`. Then sign in and repeat the [manual checklist](testing.md#manual-checklist) on production.

If sign-in returns to the login page, the redirect URI doesn't exactly match the address in the browser.

4. **Help book:** rebuild it with the production address printed in it, and hand it to the owner:
   `uv run --project backend python docs/help-book/build.py --url https://<address>` → `Datadensity-Office-Help-Book.pdf` in the repo root. Without `--url` it leaves a line to write the address on.

## B7. Slack (optional, about 15 minutes)

1. api.slack.com/apps → **Create New App → From scratch** → `Datadensity office`, your workspace.
2. **Basic Information → App Credentials:** add `SLACK_CLIENT_ID`, `SLACK_CLIENT_SECRET` and `SLACK_SIGNING_SECRET` in Render's **Environment** tab → **Save**. Wait for the restart (1–2 minutes): Slack checks the URLs below immediately.
3. **OAuth & Permissions:**
   - Redirect URL `https://<address>/api/v1/integrations/slack/callback`
   - Bot token scopes: `app_mentions:read`, `channels:history`, `channels:join`, `channels:read`, `chat:write`, `files:read`, `groups:history`, `groups:read`, `im:history`, `im:read`, `im:write`, `users:read`, `users:read.email`
4. **Event Subscriptions:** on. Request URL `https://<address>/api/v1/webhooks/slack/events`. Bot events `app_mention`, `message.im`, `message.channels`, `message.groups`. **Save**.
5. **Interactivity & Shortcuts:** on. Request URL `https://<address>/api/v1/webhooks/slack/interactions`. **Save**.
6. **App Home → Show Tabs:** Messages Tab on, and allow users to send messages.
7. In Datadensity office as owner or admin: **Integrations → Channels → Add to Slack → Allow**. The app joins every public channel and starts bringing in past messages (Integrations → **Company memory**).
8. For a private channel, invite the app there: `/invite @Datadensity office`.

**Connected before the company memory (D-058)?** Add the scopes `channels:history`, `channels:join`, `channels:read`, `groups:history`, `groups:read` and the events `message.channels`, `message.groups`, then press **Reconnect** next to Slack. Slack's free plan only gives an app the last 90 days of messages.

Integrations → Channels lists these addresses under "Addresses for the Slack and Meta app settings". Slack users are matched to members by profile email; anyone else can only send documents.

## B8. WhatsApp (optional, about 30 minutes plus Meta's template review)

The official WhatsApp Business Platform (Cloud API) only, never a personal account.
1. developers.facebook.com/apps → **Create app** → the WhatsApp use case (or **Other → Business**) → connect a Meta Business portfolio. **WhatsApp → API Setup** gives a test number; note its **Phone number ID**.
2. **Permanent token:** business.facebook.com → **Settings → Users → System users → Add** (Admin) → **Add assets** (the app and the WhatsApp account, full control) → **Generate token** with `whatsapp_business_messaging` and `whatsapp_business_management`. Keep it for step 5.
3. In Render's **Environment** tab: `WHATSAPP_APP_SECRET` (**App settings → Basic → App secret**) and `WHATSAPP_VERIFY_TOKEN` (any long random text you choose). **Save** and wait for the restart.
4. **WhatsApp → Configuration → Webhook → Edit:** callback URL `https://<address>/api/v1/webhooks/whatsapp`, the same verify token → **Verify and save**. Subscribe to the **messages** field.
5. In Datadensity office: **Integrations → Channels → WhatsApp** → phone number ID and token → **Connect WhatsApp**. Each member links their own number in **Settings → Your channels**.
6. Recommended: **WhatsApp Manager → Message templates → Create**, category **Utility**, name `approval_request`, language English (`en`), body `Approval needed: {{1}}. Submitted by {{2}}.`, two quick-reply buttons `Approve` then `Reject`. Once Meta approves it, enter the name and language in Integrations → WhatsApp. Without it, approvers who haven't written in the last 24 hours aren't notified on WhatsApp.

## B9. Xero (optional)

Open the app from A4 → **Configuration** → add the redirect URI `https://<address>/api/v1/integrations/xero/callback` (or create a separate production app the same way). Add `XERO_CLIENT_ID` and `XERO_CLIENT_SECRET` in Render. Then in Datadensity office: **Integrations → Accounting software → Connect Xero**, check the accounts and tax rates, and turn **Syncing** on.

## B10. Before outside companies use it

- **Google:** `ledgerpilot-prod` → **Audience → Publish app**. Without Gmail's scope, publishing needs no review (Google may ask to verify the app's name and homepage). Until then only test users can sign in, and access ends every 7 days.
- **Gmail** reads mail with a restricted scope. Before other companies connect their mailboxes, Google requires verification including a security assessment (CASA). Until then, connect only mailboxes listed as test users, or set `GMAIL_ENABLED=false` in Render.
- **Slack:** **Manage Distribution** on the app, so other workspaces can install it.

---

# Running production

| Task | How |
|---|---|
| Deploy | Push to `main`. Render deploys after CI passes (a minute or two of downtime on the free plan) |
| Roll back | Render → service → **Events** → an earlier deploy → **Rollback** |
| Change a setting | Render → **Environment** → **Save** (restarts the service) |
| Logs | Render → **Logs** |
| Pilot numbers, feedback | No shell on the free plan. On your machine: `cd backend && DATABASE_URL='<Supabase URI>' uv run python -m app.cli pilot-report` (or `feedback`) |
| Database | Supabase → **Table editor** / **SQL editor** |

**Limits of the free setup**
- **Memory:** 512 MB; the container uses about 200 MB idle. Render restarts the service if it runs out.
- **Database:** 500 MB, no automatic backups on Supabase Free. Export monthly: `pg_dump '<Supabase URI>' -Fc -f ledgerpilot.dump`. Business records are in each customer's spreadsheet, not here.
- **Hours:** one service awake all month uses about 744 of Render's 750 free hours. Don't add a second free service to the same account.
- **One instance:** rate limits are counted in memory, which is exact for one instance.

**Upgrading later:** a paid plan is `plan:` in `render.yaml` (then the ping can go). A custom domain: add it under the service's **Custom Domains**, set `APP_URL` to it, and add its Google, Slack, Meta and Xero URLs.
