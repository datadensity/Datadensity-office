# Launch and pilot

How LedgerPilot goes from a deployed server to its first real customers (plan §12): the launch criteria and their evidence, the go-live steps, and how the pilot runs.

## Launch criteria (plan §12)

| Criterion | Evidence | Status |
|---|---|---|
| Google authentication works | `test_auth.py`, `test_google_oauth.py`; owner sign-in on the real Google client in Phase 2 | Built. Repeat on the production client |
| Each organisation gets its own spreadsheet | `test_spreadsheet_provisioning.py`; the owner's real spreadsheet (Phase 3) | Built |
| Business records can be created and retrieved | `test_finance_api.py`, `test_finance_services.py`, `test_sheets_repository.py`; owner walkthroughs, Phases 4–9 | Built |
| Financial calculations are validated | `test_finance_rules.py` (decimal money, tax, rounding), `test_document_rules.py` (totals vs lines), the daily consistency check (D-037) | Built |
| Documents are securely stored | Files go to the organisation's own Drive folder (`drive.file` scope, D-011), served only to members (`test_documents_api.py`, `test_access_control.py`) | Built |
| AI-generated proposals require approval | Nothing is written from AI output without a person (D-026, D-030); `test_copilot_api.py`, `test_channels_api.py`, `test_approvals_api.py` | Built |
| Duplicate operations are prevented | Idempotency keys, file hashes, a database-enforced job key; `test_concurrency.py` (on SQLite and Postgres) | Built |
| Audit logs are available | Every write appends to the AuditLog tab (changed fields, who, when); approval history on each request | Built |
| Failed jobs can be recovered | Backoff and retry; Settings → Background work → Retry; `test_jobs.py`, `test_maintenance.py`; [operations.md](operations.md) | Built |

The deployment-side items (HTTPS, secrets, backups, monitoring) are in [production-readiness.md](production-readiness.md).

## Go-live steps

1. **Server and DNS:** [deployment.md](deployment.md) §1–2.
2. **Production Google client** published, with the production redirect URI (deployment.md §4). Keep Gmail off until Google has verified it.
3. **Deploy:** `./deploy.sh`. Check `https://api.DOMAIN/api/v1/health/ready` → `ok` for `database` and `redis`.
4. **Uptime monitor and Sentry** set up (deployment.md §7).
5. **Database test restore** done once (deployment.md §8).
6. **Rehearsal:** the operator signs in on production and creates an organisation, which provisions its spreadsheet. They then:
   - upload one real bill and one invoice, review and approve;
   - check the rows in the sheet and the AuditLog;
   - check the record in Xero (if connected);
   - make a backup;
   - run the spreadsheet check;
   - send a feedback message and read it with `docker compose exec api python -m app.cli feedback`.
7. **Invite the first pilot customer.**

## The pilot

**Who:** 3–5 startup founders who already keep books themselves (in a spreadsheet, or Xero), with 20–200 documents a month. INR first. One founder per company is the owner; an accountant or co-founder may be invited as approver.

**Onboarding each company (a 30-minute call):**
1. They sign in with Google at `https://app.DOMAIN` and create the organisation (currency, time zone).
2. They connect Google Drive. LedgerPilot creates the spreadsheet and the folder.
3. Settings: approval policy; invite a second approver if they want four eyes.
4. Upload last month's documents (10–20) and review them together.
5. Optional: Slack or WhatsApp; Xero (accounts, tax rates, `sync_from`, sync on after the first review).
6. Show them **Send feedback** (bottom of the sidebar), especially "AI got it wrong".

**What we validate (plan §12) and how:**

| Area | Signal | Where |
|---|---|---|
| Document ingestion | Documents read vs failed; time from upload to "needs review" | `pilot-report` (background work), Settings → Background work |
| Invoice and expense extraction | Fields corrected before approval; "AI got it wrong" feedback | Review screens, `feedback` |
| Approval experience | Requests approved vs rejected and why; time waiting | Approvals → History |
| Google Sheets reliability | Integrity issues found; Sheets errors or quota (429) in logs | Settings → Spreadsheet check, Sentry |
| Financial data accuracy | Monthly reconciliation of LedgerPilot totals against the bank statement and Xero | A call with each founder at month end |
| Communication integrations | Messages handled vs ignored vs failed | Inbox, `pilot-report` |

**Rhythm:**
- **Daily** (operator, 5 minutes): uptime alerts, Sentry, `pilot-report 1`, new feedback.
- **Weekly:** a 15-minute call with each founder. Read the week's feedback together. Fix the top two problems.
- **After 4 weeks:** decide on the MVP release.

**MVP release when:**
- each pilot company has run one month-end through LedgerPilot;
- totals reconcile with the bank and Xero;
- no data was lost or duplicated;
- extraction needs a correction on fewer than 1 in 5 documents;
- founders say they would keep using it.
