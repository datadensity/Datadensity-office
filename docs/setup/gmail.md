# Gmail setup

Connects one mailbox to an organisation (Phase 8). LedgerPilot reads new mail in it, read-only: bills, receipts and invoices sent as PDF, JPEG or PNG are filed in Documents; instructions from members become drafts in the Inbox. It never sends, deletes or changes mail.

Uses the Google Cloud project from [google-cloud.md](google-cloud.md). About 5 minutes.

## 1. Enable the Gmail API

Google Cloud Console → **APIs & Services → Library** → search **Gmail API** → **Enable**.

## 2. Add the scope to the consent screen

**Google Auth Platform → Data access → Add or remove scopes** → add
`https://www.googleapis.com/auth/gmail.readonly` → **Update** → **Save**.

`gmail.readonly` is a **restricted** scope:

- While the app is in **Testing**, only the listed test users can grant it, and Google shows an "unverified app" screen (Continue to proceed). Fine for development and pilots.
- Before other companies connect their mailboxes in production, Google requires **verification** of restricted scopes, including a security assessment (CASA). Plan for it before launch (Phase 12), or use a dedicated mailbox per customer that you add as a test user.

## 3. Connect

1. Sign in to LedgerPilot as an **owner or admin** with the Google account whose mailbox should be read. A shared address such as `finance@yourcompany.com` works best: sign in as it (invite it to the organisation first, as an admin).
2. **Integrations → Channels → Connect Gmail**, and tick the Gmail permission at Google.
3. The first check looks back two days; later ones run every `GMAIL_POLL_MINUTES` (default 5) and on **Check now**.

## What is taken in

- A message with a PDF, JPEG or PNG attachment (the files become Documents; other files are listed but not filed).
- Any message from a member's address (read by the copilot as an instruction or question).
- A message whose subject mentions finance (invoice, bill, receipt, payment, statement, …).

Everything else is skipped and never stored. Sent mail, drafts, spam and trash are ignored.

## Notes

- Polling, not push: push notifications need a Pub/Sub topic per deployment; polling needs nothing extra (decisions.md D-030).
- Disconnecting Gmail in Integrations stops reading but keeps the Google grant, which also serves Drive. To revoke everything, disconnect Google Drive too, or remove LedgerPilot at https://myaccount.google.com/permissions.
