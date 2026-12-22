# Xero setup

Connects one Xero organisation to a LedgerPilot organisation (Phase 10). Xero stays the books of record. LedgerPilot sends approved invoices and expenses to it as sales invoices and bills, creates the customers and vendors they need, and voids what it sent if the record is cancelled later. It never reads or changes anything else in Xero.

About 10 minutes. You need a Xero login with the **Adviser** or **Standard** role in the Xero organisation.

## 1. Create a Xero app

1. Go to https://developer.xero.com/app/manage → **New app**.
2. **Integration type:** Web app. **Company or application URL:** your LedgerPilot address (locally `http://localhost:3000`).
3. **Redirect URI:** `{PUBLIC_API_URL}/api/v1/integrations/xero/callback`. Locally that is
   `http://localhost:8000/api/v1/integrations/xero/callback` (Xero accepts `http://localhost`). It must match exactly, and Integrations → Accounting software shows the address in use under "Xero · Redirect URI".
4. Create the app, then **Configuration → Generate a secret**. Copy the client id and the secret. The secret is shown once.

## 2. Configure LedgerPilot

In `backend/.env`:

```env
XERO_CLIENT_ID=...
XERO_CLIENT_SECRET=...
```

Restart the backend. Never commit `.env`.

### Scopes

Default: `openid profile email offline_access accounting.invoices accounting.contacts accounting.settings.read`.

- `offline_access` gives a refresh token (60 days, renewed on every use), so syncing continues without anyone signing in.
- Xero apps created on or after 2 March 2026 use **granular** scopes. The three `accounting.*` names above are LedgerPilot's best reading of Xero's list and **have not been checked against a live app**. If Xero refuses the connection with an "invalid scope" error, look up the names in your app's scope list (invoices, contacts, read-only settings) and set them in `XERO_SCOPES`, space-separated.
- Older apps use the broad scopes `accounting.transactions accounting.contacts accounting.settings.read`; set those in `XERO_SCOPES` if your app is older.

## 3. Repair the spreadsheet (schema v6)

Phase 10 adds columns to the **AccountingSync** tab. Integrations → Google account → **Repair spreadsheet** once (owner or admin). Until then, syncing fails with a schema message.

## 4. Connect

1. Sign in as an **owner or admin**. Integrations → Accounting software → **Connect Xero**, and approve at Xero.
2. If you have several Xero organisations, pick **one** on Xero's screen. LedgerPilot uses the organisation you most recently authorised. A Xero organisation can be connected to only one LedgerPilot organisation.
3. Syncing starts **off**. Check the settings that appear:
   - **Sales account** (default 200) and **Expense account** (default 429, else 400). Expense categories can have their own account.
   - **Send records dated from**: defaults to the day you connected, so old records are not sent twice if they are already in Xero.
   - **Post as**: **Drafts** (default; someone approves them in Xero) or **Approved** (posted straight away).
   - **Tax rates**: each line's rate is matched to a Xero tax rate with the same percentage. The table shows what will be used. A rate with no match stops that record with a clear message.
4. Turn **Syncing** on and save. A first sync runs straight away.

## What is sent, and when

| In LedgerPilot | In Xero |
|---|---|
| Invoice approved, sent, part paid or paid | Sales invoice (ACCREC) with the same number |
| Expense approved | Bill (ACCPAY); expenses without a vendor use the contact "Unspecified vendor (LedgerPilot)" |
| Customer or vendor | Found by exact name, or created |
| A sent record is cancelled | Draft or submitted → deleted; approved → voided; **paid → refused** (handle it in Xero) |

Syncs run 10 s after an approval, after an approved change is applied, on **Sync now**, and every `ACCOUNTING_POLL_MINUTES` (15). Each sync sends at most 20 records, then continues a minute later.

## When something fails

- **Integrations → Sync log** lists every record sent, with its number in Xero, and the reason when Xero refused one.
- Outages and rate limits are retried automatically, and nothing is sent twice: each create carries an idempotency key.
- A refusal (for example a locked period, or an archived account) is retried up to 3 times with later syncs, then waits for **Retry** in the sync log after you fix the cause.
- If Xero access is revoked or expires, the connection shows **Needs attention**. Use **Reconnect**.

## Not synced (yet)

Payments, credit notes, attachments, and later edits to a customer's or vendor's details. A record changed after it was sent is not resent: change it in Xero too.

## Disconnecting

**Disconnect** removes the Xero connection and LedgerPilot's tokens. Records already in Xero stay there, and the sync log is kept. You can also remove the app at https://go.xero.com/Settings/ConnectedApps.
