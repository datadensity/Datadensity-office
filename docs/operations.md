# Operations runbook

How to watch Datadensity office in production, and what to do when something goes wrong (plan §11: monitoring, recovery procedures). Production runs on Render free with Supabase ([setup.md](setup.md) Part B). Each procedure says who can do it: an **operator** (has the Render and Supabase accounts) or an **owner** (of an organisation, in the app).

## What to watch

| Signal | Where | Healthy | Alert when |
|---|---|---|---|
| API is up | `GET /api/v1/health` | 200 | not 200 for 1 minute |
| API can serve (database reachable) | `GET /api/v1/health/ready` | 200 | 503: check Supabase, and `DATABASE_URL` in Render |
| Background work is flowing | `GET /api/v1/health/jobs` | 200, `"status": "ok"` | 503: a due job has waited over 10 minutes (workers down or overloaded) |
| Errors | Sentry (if `SENTRY_DSN` is set), else logs at `ERROR` | none new | any new issue; jobs that "gave up" are errors |
| Logs | Render → **Logs** (JSON) | — | search by `request_id` (also returned in `X-Request-ID` and in every error body) |

`/health/jobs` returns counts only (waiting, running, failed in 24 h, oldest wait), never anything about an organisation, so an external uptime monitor can poll it. The cron-job.org ping on `/api/v1/health` also emails you when it fails, if you turn notifications on.

In the app, managers see the same for their organisation under **Settings → Background work**: what is waiting, and what failed in the last 30 days with the reason and a **Retry** button.

## Routine work the system does itself

| What | When | Where |
|---|---|---|
| Spreadsheet backup (a Drive copy) | weekly per organisation, if on (default); newest 8 kept | `services/maintenance/backups.py` |
| Integrity check (rows and cross-record) | daily per organisation; the latest result is kept | `services/maintenance/integrity.py` |
| Housekeeping: ended sessions, finished jobs (14 days; failed 90), idempotency keys (30 days) | daily per worker process | `services/maintenance/housekeeping.py` |
| Failed job retries | exponential backoff, 5 s doubling to 5 min, up to each job's attempt limit | `jobs/queue.py` |

These run in the job worker: in the API process when `JOBS_IN_PROCESS=true`, otherwise in `python -m app.worker`. If no worker runs, `/health/jobs` goes to 503 within 10 minutes.

## Procedures

### A job failed
1. **Owner or admin:** Settings → Background work shows the job, its reason and when it failed.
2. Fix the cause the reason names: Google access expired (reconnect Drive), a Xero account archived, a spreadsheet tab renamed (Repair), and so on.
3. Press **Retry**. Jobs are safe to run again: every handler re-checks the current state first, and creates in Sheets and Xero carry idempotency keys.

Operator equivalent: `UPDATE jobs SET status='QUEUED', attempts=0, run_after=now(), finished_at=NULL WHERE id=…`. The app's Retry does exactly this, and refuses if a run with the same dedupe key is already waiting.

### Workers are behind (`/health/jobs` 503)
1. Check that the service is awake (the cron-job.org ping is running) and the logs show `job worker started` after the last restart.
2. Check the database is reachable (`/health/ready`).
3. A job that crashed its worker is picked up again when its lease expires (20 minutes). On its last attempt it is marked failed instead of looping.
4. Sustained load: move to a paid Render plan, or run a separate worker (`python -m app.worker`) and set `REDIS_URL` (D-038).

### The company memory is full, or an import stopped
Integrations → **Company memory** shows each import and its reason.
- **Full:** the memory reached `MEMORY_MAX_MB` (350). New items are still kept. On a paid database raise the value; on Supabase Free (500 MB in all) keep it. A lower `MEMORY_HISTORY_YEARS` only limits later imports: to go down in size, **Forget everything**, then **Import the past again**. Added WhatsApp chats must then be added again.
- **Sizes, measured on Postgres 17 with vectors:** about 7 KB for a piece of 700 characters, somewhat more for a full one (1,500). A short message is one piece; an email with a long PDF is many. So 350 MB holds roughly 40,000–50,000 pieces.
- **Speed, measured with 30,000 pieces on a laptop:** by meaning about 10 ms, by words 30–180 ms. The answer's own time is Claude's, a few seconds.
- **Needs attention:** the message says what to do (for Slack, usually new permissions: [setup.md](setup.md) B7). It is tried again by itself after a day, or at once with **Import the past again**.

### Someone changed the spreadsheet by hand and broke it
1. **Owner or admin:** Settings → Spreadsheet check → **Check now**. The table lists each problem with its tab and row. Typical causes are a deleted customer, an edited total, or a row typed in by hand.
2. Small problems: fix the cell in Google Sheets. Use Google's **File → Version history** to see who changed what, and restore single cells.
3. Large problems: restore a backup (next procedure).
4. Missing tabs or columns (e.g. after an update): Integrations → Google account → **Repair spreadsheet**.

### Restore the spreadsheet from a backup
**Owner only**, in Settings → Backups → **Restore** on the backup to go back to.

What happens:
1. The current spreadsheet is backed up first ("… before restore").
2. A fresh copy of the chosen backup becomes the live spreadsheet. The backup itself stays unchanged.
3. The previous live spreadsheet is renamed "Datadensity office Finance DB (replaced …)" and left in the folder. Nothing is deleted.
4. The structure is repaired to the current version.
5. Accounting sync is **paused**: records sent to Xero after the backup was made are not in the restored map, and would otherwise be sent again. Check Xero, then turn sync on again in Integrations.

Restore at a quiet time. Changes saved by others during the restore may land in the replaced spreadsheet.

To undo a restore, restore the "before restore" backup.

### The spreadsheet or Drive folder was deleted
- **In the Drive bin (30 days):** the owner restores it from the bin in Google Drive. Datadensity office finds it again (Integrations shows it ready).
- **Gone:** the owner restores the newest backup (above). Backups are separate files in the same folder. If the whole folder is gone, ask Google Workspace admin recovery, or use a downloaded `.xlsx` copy (next item) imported into a new spreadsheet after **Repair**.
- **Off-Google copy:** Settings → Backups → "download the live spreadsheet" (or **Download** on a backup) saves an `.xlsx`. Suggest owners keep a monthly one.

### Back up and restore the platform database
The database holds users, sessions, memberships, encrypted tokens, jobs, backups and integrity reports. Business records are in Sheets.

- **Supabase Free (production)** has no automatic backups. Export monthly from your machine: `pg_dump '<Supabase URI>' -Fc -f ledgerpilot-$(date +%F).dump`. Restore into an empty database: `pg_restore -d '<URI>' --no-owner ledgerpilot-….dump`, then `uv run alembic upgrade head`.
- **Paid managed Postgres:** use the provider's automated backups with point-in-time recovery (daily at least, keep 7 to 30 days). Manual backup: `pg_dump -Fc "$DATABASE_URL" > ledgerpilot-$(date +%F).dump`. Restore: `pg_restore -d "$DATABASE_URL" --clean ledgerpilot-….dump`, then `uv run alembic upgrade head`.
- **SQLite (single machine):** `sqlite3 ledgerpilot.db ".backup 'ledgerpilot-$(date +%F).db'"` while running, or copy the file while stopped.
- Backups contain encrypted tokens. Keep them as safe as the database, and keep `TOKEN_ENCRYPTION_KEYS` **separately**: a backup can't be decrypted without them, and the keys are useless without the backup.
- After restoring an old database: sessions created since are gone (people sign in again); connections made since need reconnecting.

### Rotate the encryption key
Do this yearly, and at once if a key may have leaked.
1. `uv run python -m app.cli keys` prints a new key (use only its `TOKEN_ENCRYPTION_KEYS` value).
2. Prepend it: `TOKEN_ENCRYPTION_KEYS=<new>,<old>`. Deploy. New tokens are encrypted with the new key, and old ones still decrypt.
3. `uv run python -m app.cli reencrypt` re-encrypts every stored token with the new key.
4. Remove the old key from `TOKEN_ENCRYPTION_KEYS`. Deploy.

`SECRET_KEY` signs only short-lived values (OAuth state, 10 minutes). Change it at any time. Sign-ins in progress at that moment must start again.

### A token or secret may have leaked
| What leaked | Do |
|---|---|
| `TOKEN_ENCRYPTION_KEYS` together with a database backup | Rotate the key (above), **and** have owners reconnect Google, Gmail, Slack and Xero (the old refresh tokens are exposed). Revoke at the providers if possible. |
| A Google, Slack or Xero client secret | Create a new secret in that provider's console, update the env var, deploy. Existing grants keep working. |
| `ANTHROPIC_API_KEY` | Revoke it in the Claude Console, create a new one, deploy. |
| A user's session cookie | The user (Settings → Signed-in devices → Sign out everywhere else), or an operator: `DELETE FROM user_sessions WHERE user_id = …`. |
| WhatsApp access token | Generate a new one at Meta; the owner enters it in Integrations → WhatsApp. |

### Google access for an organisation stopped working
Symptoms: "Google access has expired", jobs failing with `google_reauth_required`. The owner reconnects Google Drive (Integrations → Google account). Failed jobs can then be retried.

### Xero access stopped working
The connection shows **Needs attention**, and syncing stops (nothing is lost; records wait). The owner presses **Reconnect** in Integrations → Accounting software. Retry failed records in the sync log.

### The service is down or keeps restarting
1. Render → **Events** and **Logs**. A failed migration or a missing environment variable stops the container at start.
2. Memory over 512 MB ("out of memory" in Events): Render restarts the service. Very large documents processed together can cause it.
3. A bad deploy: Render → **Events** → an earlier deploy → **Rollback**.
4. Spreadsheets and documents are in the customers' Drives and are not affected.

### Supabase is lost or paused
A free project pauses after a week without activity (the ping prevents that); resume it in Supabase. If the project is gone: create a new one ([setup.md](setup.md) B3), restore the newest export, and set the new `DATABASE_URL` in Render. Sessions made after the export are gone, so people sign in again; connections made since need reconnecting.

## Incident checklist
1. Note the time, the symptom and the request IDs.
2. Check `/health`, `/health/ready`, `/health/jobs` and the error tracker.
3. Contain: if jobs are doing harm, set `JOBS_IN_PROCESS=false` in Render. Requests still work, and jobs wait.
4. Fix, then retry the failed jobs.
5. Write it up (cause, impact, fix, and what prevents it next time) in the commit or issue that fixes it.
