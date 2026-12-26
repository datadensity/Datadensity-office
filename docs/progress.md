# Progress

Where Datadensity office stands against [plan.md](plan.md). Two separate questions per phase:

- **Built:** the code exists and passes the automated tests (424 backend tests on SQLite and Postgres, 10 browser tests, frontend typecheck, lint and build, CI on every push). The tests use fakes for Google, Claude, Slack, Meta and Xero.
- **Tried by hand:** someone used it in a browser against the real services. Only this proves the real integrations work.

| # | Phase | Built | Tried by hand |
|---|---|---|---|
| 1 | Foundation | Yes | Yes (runs locally) |
| 2 | Google sign-in, organisations | Yes | Yes, with the new `ledgerpilot-dev` client (2026-12-22) |
| 3 | Google Sheets storage | Yes | Yes: spreadsheet created (2026-12-22) |
| 4 | Finance records (customers, vendors, invoices, expenses) | Yes, plus invoice PDFs (D-043) | Records and invoice PDF: yes (2026-12-22) |
| 5 | Documents and AI reading | Yes | A real PDF bill read and turned into an expense (2026-12-22). Not yet: duplicate refusal, receipt photo |
| 6 | AI copilot | Yes | Yes: drafts and questions with real Claude calls (2026-12-22) |
| 7 | Approvals and team | Yes | Submit and approve by one person (2026-12-22). Second approver skipped: the owner approves alone |
| 8 | Gmail, Slack, WhatsApp | Yes | Gmail: yes, a PDF by email reached Documents (2026-12-22). Slack, WhatsApp: on production |
| 9 | Dashboard and UX | Yes | No |
| 10 | Xero sync | Yes | No |
| 11 | Security and reliability | Yes | Restore: yes (by mistake; it kept every copy as designed). Back up now, integrity check, feedback: not yet |
| 12 | Deployment | Yes: Render free + Supabase, image tested locally | Live on Render (z477) |
| 13 | Banking part 1: bank and cash accounts (D-047) | Yes | No |
| 14 | HR part 1: employees and onboarding (D-048) | Yes | Yes: an employee onboarded and the welcome email received (2026-12-25) |
| 15 | HR part 2: employee portal and reimbursements (D-049) | Yes | Yes: a claim approved and paid, both emails received (2026-12-25) |
| 16 | HR part 3: salary and offboarding (D-050) | Yes | Yes: an employee offboarded and the relieving letter received (2026-12-25) |
| 17 | HR part 4: salary and TDS (D-051) | Yes | Yes: a payroll month paid and the payslip email received (2026-12-25) |
| 18 | Renamed to Datadensity office; help book in the repo (D-052) | Yes | Live on Render (4i7m) |
| 19 | Onboarding link emailed to the new employee (D-053) | Yes | No |
| 20 | Browser end-to-end tests: six flows in Playwright, in CI (D-054) | Yes: 7 tests pass, twice in a row | Not applicable |
| 21 | One mailbox per organisation, replaced only when confirmed (D-055) | Yes (API test and `06-team`) | No |
| 22 | Mail memory: the copilot searches new email and its documents; invoices in the email body are filed (D-056) | Yes: SQLite, Postgres with and without pgvector, `07-mail-memory` | No |
| 23 | Copilot chats are kept: New chat, history, reopened after leaving the page (D-057) | Yes: API tests, `08-copilot-chats` | No |
| 24 | Company memory: past and sent email, Slack channels, WhatsApp and all documents, searched from the copilot (D-058) | Yes: SQLite, Postgres with and without pgvector, `07-mail-memory` | No |

## Now

1. **Local credentials from scratch:** [setup.md](setup.md), Part A. Done: Google `ledgerpilot-dev`, Claude key.
2. **Manual checklist locally:** [testing.md](testing.md#manual-checklist). Sections 1–4 done (section 3: duplicate upload and photo still to try). Fixed on the way: "database is locked" when the sign-in's last-seen time was refreshed (SQLite).
3. **Production from scratch:** [setup.md](setup.md), Part B, then the checklist again on production, including Slack and WhatsApp.
4. **Pilot:** 3–5 founders who keep their own books (plan §12). Feedback arrives through **Send feedback** in the app (`app.cli feedback`).

## What each phase delivered

1. **Foundation:** FastAPI (`create_app`, `/api/v1`, one error envelope, request IDs, health checks) and Next.js (design tokens, sidebar shell, typed API client). Docker images, CI.
2. **Sign-in and organisations:** Google OAuth with PKCE, server-side sessions in an HTTP-only cookie, Drive as a separate grant, encrypted refresh tokens, organisations with roles OWNER / ADMIN / MEMBER (D-009 to D-012).
3. **Sheets storage:** one spreadsheet per organisation, created and repaired from one plan, columns found by header, optimistic versions, idempotency keys, per-organisation write lock, audit log, hand-edit detection (D-013 to D-016).
4. **Finance:** exact decimal money, invoice and expense lifecycles, duplicate warnings, customers and vendors, line sets (D-018 to D-022). Invoice PDFs with the organisation's invoice details (D-043).
5. **Documents:** upload to Drive, background job queue, Claude reads PDFs and photos into a fixed schema, deterministic checks and proposals (D-023 to D-025).
6. **Copilot:** instructions become drafts a person confirms; questions are answered by fixed read-only queries (D-026).
7. **Approvals:** requests pinned to a record version and fingerprint, executed exactly once; approval policy; team invitations (D-027, D-028).
8. **Channels:** one message pipeline for Gmail, Slack and WhatsApp; only members give instructions; approvals from chat (D-029 to D-031).
9. **Dashboard:** overview, "waiting for you", activity, sidebar counts (D-032).
10. **Xero:** provider-neutral adapter, sync of approved invoices and expenses with idempotency keys (D-033).
11. **Security and reliability:** organisation guard, body and rate limits, headers, idle sessions, log redaction, spreadsheet backups and restore, daily integrity checks, housekeeping ([security.md](security.md), [operations.md](operations.md), D-034 to D-037).
12. **Deployment:** one Render free container with the app and the API, Supabase Postgres, in-app feedback and operator commands (D-039, D-041, D-042).
13. **Banking, part 1:** bank, cash, card and wallet accounts with opening balances; invoice payments and paid expenses land in an account; transfers and other entries; passbook with a running balance; void instead of delete; Copilot payments and balances (D-047). Part 2 (statement import and reconciliation) and part 3 (bank feeds) are next.
14. **HR, part 1:** add an employee by name and role, a one-time 24-hour onboarding link, the employee's form (details, Aadhaar/PAN/photo uploads, policies, PIN), a welcome email from Gmail with the joining letter and E-ID card, the employee register in Sheets and documents in Drive (D-048).
15. **HR, part 2:** the employee portal (code + PIN, lockout, PIN reset links, ID card and joining letter), expense claims with a receipt or a reason, approval that books an expense, payment from a bank or cash account, emails on each decision; sidebar grouped into Finance and HR (D-049).
16. **HR, part 3:** the monthly gross salary set when adding an employee (Annexure B of the joining letter, shown in the portal); offboarding with reason and last working day, Leaving until that day, then Left with a relieving letter filed in Drive and emailed; the portal read-only for 90 days after (D-050).
17. **HR, part 4:** monthly payroll under the new tax regime: pro-rating, unpaid leave, one-off additions, Basic/HRA/Special split, monthly TDS that spreads the year and catches up, held / not held with a reason on every payslip, approval booking net pay and TDS, payment with payslips emailed and filed, the TDS challan, the TDS register, opening figures, payslips in the portal (D-051).
18. **Rename and help book:** everything people see says Datadensity office; machine identifiers keep `ledgerpilot`. The help book is built from `docs/help-book/build.py`, with the deployment's address (`--url`) and a first-time setup section for the owner (D-052).
19. **Onboarding link by email:** adding an employee needs their personal email; the link is emailed from the connected Gmail at once (and again with "Email a new link"), the form starts with that email, and a failure shows the reason with the link to copy (D-053).

## Open

**Needs a real run** (fakes only so far)
- Claude: prompt quality on real documents and real copilot phrasing.
- Slack, Meta (WhatsApp), Gmail and Xero APIs. Xero's granular scope names are unverified (`XERO_SCOPES`).
- Postgres on Supabase through the session pooler; Render free plan memory under real documents.
- Sentry with a real DSN.

**Known gaps**
- Invoice PDFs: no CGST/SGST/IGST split or HSN/SAC codes; Latin-script text only (no ₹ sign, no Devanagari) until a font is embedded.
- Payments by instruction work in the Copilot (D-047); from email, Slack and WhatsApp messages, payment confirmations and credit notes still propose nothing.
- Banking: no statement import or reconciliation yet (part 2), no live bank feeds (part 3). One currency per account; no cheque clearing dates.
- HR: payroll is new regime and TDS only (no PF, ESI, professional tax, old regime or investment declarations); Form 138 and Form 130 are filed by the CA from the TDS register; 2026-27 rates rest on secondary sources until the CA confirms; at most 200 people per run. No experience certificate or full and final statement. A leaver can't be re-hired under the same code. Claims are in one currency, the organisation's; no claim advances or per-category limits. The policies template is a starting point, not legal advice.
- Copilot drafts can't be opened in the full form before saving.
- Lists return everything (no pagination). Sheets read quota is the expected limit; add a short read cache if it is hit.
- Xero: payments, credit notes, attachments and contact updates are not synced; edits after sending are not resent. TallyPrime later.
- WhatsApp numbers are linked without a confirmation code. No email notifications.
- Sidebar counts refresh on a timer. Activity shows "Updated", not what changed.
- Frontend has no unit tests (browser flows: D-054). The frontend CSP still allows `'unsafe-inline'` scripts.
- Gmail for other companies needs Google's restricted-scope verification (CASA).
- Company memory: one mailbox per organisation, not each employee's. WhatsApp chats outside the business number come in only as exported files, and not by themselves. No Slack direct messages between people. Past scans and photos have no searchable text. Amounts of past invoices are read by rules and can be wrong. Asked through Slack or WhatsApp, the answer comes without the table.
- Payment execution is outside the MVP (plan §7.4).
