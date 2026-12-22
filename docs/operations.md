# Operations runbook

How to watch LedgerPilot in production, and what to do when something goes wrong (plan §11: monitoring, recovery procedures). Each procedure says who can do it: an **operator** (has the servers and the database) or an **owner** (of an organisation, in the app).

## What to watch

| Signal | Where | Healthy | Alert when |
|---|---|---|---|
| API is up | `GET /api/v1/health` | 200 | not 200 for 1 minute |
| API can serve (database and Redis reachable) | `GET /api/v1/health/ready` | 200 | 503; take the instance out of the load balancer (readiness probe) |
| Background work is flowing | `GET /api/v1/health/jobs` | 200, `"status": "ok"` | 503: a due job has waited over 10 minutes (workers down or overloaded) |
| Errors | Sentry (if `SENTRY_DSN` is set), else logs at `ERROR` | none new | any new issue; jobs that "gave up" are errors |
| Logs | stdout, JSON with `LOG_JSON=true` | — | search by `request_id` (also returned in `X-Request-ID` and in every error body) |

`/health/jobs` returns counts only (waiting, running, failed in 24 h, oldest wait), never anything about an organisation, so an external uptime monitor can poll it.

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
1. Check that the worker process (or API with `JOBS_IN_PROCESS=true`) is running and its logs show `job worker started`.
2. Check the database is reachable (`/health/ready`).
3. A job that crashed its worker is picked up again when its lease expires (20 minutes). On its last attempt it is marked failed instead of looping.
4. Scale workers horizontally (Postgres required for more than one process: they share write locks through it, D-012).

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
3. The previous live spreadsheet is renamed "LedgerPilot Finance DB (replaced …)" and left in the folder. Nothing is deleted.
4. The structure is repaired to the current version.
5. Accounting sync is **paused**: records sent to Xero after the backup was made are not in the restored map, and would otherwise be sent again. Check Xero, then turn sync on again in Integrations.

Restore at a quiet time. Changes saved by others during the restore may land in the replaced spreadsheet.

To undo a restore, restore the "before restore" backup.

### The spreadsheet or Drive folder was deleted
- **In the Drive bin (30 days):** the owner restores it from the bin in Google Drive. LedgerPilot finds it again (Integrations shows it ready).
- **Gone:** the owner restores the newest backup (above). Backups are separate files in the same folder. If the whole folder is gone, ask Google Workspace admin recovery, or use a downloaded `.xlsx` copy (next item) imported into a new spreadsheet after **Repair**.
- **Off-Google copy:** Settings → Backups → "download the live spreadsheet" (or **Download** on a backup) saves an `.xlsx`. Suggest owners keep a monthly one.

### Back up and restore the platform database
The database holds users, sessions, memberships, encrypted tokens, jobs, backups and integrity reports. Business records are in Sheets.

- **Postgres on the pilot server ([deployment.md](deployment.md)):** the `db-backup` service dumps nightly at 02:30 UTC and keeps 14. `deploy.sh` adds one before every migration. List the dumps with `deploy/scripts/restore-db.sh`. Restore with `deploy/scripts/restore-db.sh ledgerpilot-<stamp>.dump`: it asks you to type RESTORE, stops the API and workers, restores, migrates and starts them again. Copy the dumps off the server daily (deployment.md §8).
- **Managed Postgres:** use the provider's automated backups with point-in-time recovery (daily at least, keep 7 to 30 days). Manual backup: `pg_dump -Fc "$DATABASE_URL" > ledgerpilot-$(date +%F).dump`. Restore: `pg_restore -d "$DATABASE_URL" --clean ledgerpilot-….dump`, then `uv run alembic upgrade head`.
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

### Redis is down
Rate limits stop counting and requests are let through ("rate limiter unavailable" warnings in the logs). Readiness reports `redis` failing. Nothing else depends on Redis. Restart it with `docker compose restart redis`; it keeps no data.

### The whole server is lost
1. Create a new server and point DNS at it (deployment.md §1–2). The certificates are issued again on their own.
2. Clone the code, restore `deploy/.env` and `deploy/backend.env` from your password manager, then `./deploy.sh`.
3. Copy the newest off-server dump into the `db-backups` volume and run `deploy/scripts/restore-db.sh <file>`.
4. Spreadsheets and documents are in the customers' Drives and are not affected. Sessions made after the dump are gone, so people sign in again.

## Incident checklist
1. Note the time, the symptom and the request IDs.
2. Check `/health`, `/health/ready`, `/health/jobs` and the error tracker.
3. Contain: stop the worker if jobs are doing harm (`JOBS_IN_PROCESS=false` and stop `app.worker`). Requests still work, and jobs wait.
4. Fix, then retry the failed jobs.
5. Write it up in [worklog.md](worklog.md): cause, impact, fix, and what prevents it next time.
