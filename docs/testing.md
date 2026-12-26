# Testing

How Datadensity office is tested, and where each part of plan §11 is covered.

## Running

```bash
cd backend
uv run pytest            # everything, about 1.5 minutes
uv run pytest -k concurrency tests/test_concurrency.py   # one area
uv run ruff check . && uv run ruff format --check .

# the same suite against Postgres (CI does this; any empty database works)
docker run -d --name lp-test-pg -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=t -p 55432:5432 postgres:17-alpine
TEST_DATABASE_URL=postgresql+asyncpg://test:test@localhost:55432/t uv run pytest

cd frontend
npx tsc --noEmit && npm run lint && npm run build

# browser end-to-end: builds into .next-e2e, starts both servers, runs every flow
npx playwright install chromium   # once
npm run e2e                       # about a minute after the build
npm run e2e:report                # the HTML report, with traces of any failure
```

## How the tests are built

- **The real app, fake outside world.** API tests run the FastAPI app end to end on a temporary SQLite database. Every external service is an in-memory fake behind `httpx.MockTransport`, close enough to the real API that the production client code runs unchanged:
  - Google Sheets, Drive and Gmail: `tests/fake_google_apis.py`;
  - Slack and Meta: `tests/fake_channel_apis.py`;
  - Xero: `tests/fake_xero.py`.
- **No billed AI calls.** The document reader and the copilot are replaced by `FakeReader` and `FakeCopilot`, which return what each test queues (`tests/support.py`).
- **Pure rules are tested directly.** Money, tax and matching, approvals, copilot parsing, channel intake, accounting mapping and consistency rules are pure functions with their own tests.
- **Background jobs run on demand.** The `jobs` fixture runs every due job in the app's own event loop, so a test can assert on the state before and after.
- **Vectors without Voyage.** `FakeEmbedder` (`tests/support.py`) gives a few words the same meaning ("rent" and "lease"), enough to show search by meaning finding other words. `@pytest.mark.words_only` runs a test without it.
- **Two databases.** By default each test gets a fresh SQLite file. With `TEST_DATABASE_URL` set, each test starts from an empty Postgres schema, which exercises the advisory write lock and Postgres SQL. This run found a migration that only worked on SQLite.
- **Concurrency is real.** `tests/test_concurrency.py` sends requests at the same moment through an async client on the app's event loop. They interleave at every await (database, fake Google, locks).

## Browser end-to-end tests (D-054)

`frontend/e2e/` drives the real web app in Chromium with Playwright. The frontend is a production build behind its own `/api/v1` proxy, as on Render. The backend is the real app run by `backend/tests/e2e_server.py`, with the same fakes as the API tests, a throwaway SQLite database and a fake Google consent page. It never touches a real database, spreadsheet, Drive, Gmail or AI model. Test-only `/__e2e/...` endpoints reset the data, choose who signs in, put mail in the fake inbox, queue what the fake reader and copilot return, and list the emails the app sent. The production image copies only `backend/app`, so none of this ships.

| Spec | Flow |
|---|---|
| `01-setup` | Owner signs in, creates the organisation, connects Drive, creates the spreadsheet; signed-out visitors go to sign-in |
| `02-finance` | Bank account, customer, invoice draft → approved → sent → paid (bank balance moves), an expense |
| `03-people` | Add employee → onboarding link emailed → form with documents → welcome email with E-ID and joining letter; link single-use, wrong PIN refused, portal sign-in |
| `04-email-intake` | Gmail connected → a bill in the inbox becomes a document → draft expense; self-sent mail is read, mail sent only to others is not |
| `05-payroll-claims` | Portal claim → approved → paid, with emails; payroll month started → approved → paid, payslip emailed and in the portal |
| `06-team` | Admin and member invited; the admin sees the owner's data; replacing the owner's mailbox asks first, naming both; a member sees no HR pages and can't connect channels |
| `07-mail-memory` | Two emailed invoices and one written in an email → read → Integrations shows the company memory → the Copilot lists the invoices over ₹2,50,000 with links to Gmail. A two-year-old email and an exported WhatsApp chat are found, nothing of the past is in Documents, and forgetting stops the import |
| `08-copilot-chats` | A draft confirmed in a chat → leave the page and come back: the chat and the saved record are still there → **New chat** → reload keeps it → open the first chat from the history → delete one |

CI runs the suite on every push (job **Browser end-to-end**) and keeps the report when it fails.

## Plan §11 coverage

### Functional
| Area | Tests |
|---|---|
| Google authentication | `test_auth.py`, `test_google_oauth.py` |
| Organisation creation, team, roles | `test_organizations.py`, `test_team.py` |
| Spreadsheet provisioning and repair | `test_spreadsheet_provisioning.py`, `test_sheets_repository.py` |
| CRUD (customers, vendors, invoices, expenses) | `test_finance_api.py`, `test_finance_services.py` |
| Document upload, OCR and AI extraction (fake reader), review | `test_documents_api.py`, `test_document_rules.py`, `test_claude_adapters.py` |
| Financial validation | `test_finance_rules.py`, `test_finance_services.py` |
| Approval workflows | `test_approvals_api.py`, `test_approvals_service.py`, `test_approval_rules.py` |
| Copilot | `test_copilot_api.py`, `test_copilot_rules.py` |
| Message processing (Gmail, Slack, WhatsApp) | `test_channels_api.py`, `test_channel_rules.py` |
| Mail memory: only new mail kept, PDF text searchable, search by words and by meaning (fake embedder), Gmail search for older mail, invoices over an amount, an invoice in the email body filed as a PDF, managers only, owner forgets | `test_mail_memory.py` |
| Company memory: Slack channels joined and read back with threads and files, messages as they come, missing permissions, answers refused in a channel, WhatsApp messages and exported chats (added twice), uploaded and earlier documents, the size limit, amounts by rules, text of Word and Excel files | `test_company_memory.py` |
| Accounting synchronisation | `test_accounting.py` |
| Overview | `test_overview_api.py` |
| Bank and cash accounts, payments into accounts, transfers, voids, sheet upgrade | `test_banking.py` |
| Employees: Aadhaar/PAN/PIN rules, E-ID card, onboarding link emailed (or the reason it wasn't) to welcome email, expired and replaced links, changed policies, members kept out | `test_employees.py` |
| Employee portal and reimbursements: code + PIN sign-in, scoped cookie, lockout and reset link, PIN change signs out other devices, claim → approve → expense → pay with bank balance and emails, reject, withdraw, privacy between employees, members kept out | `test_reimbursements.py` |
| Salary and offboarding: salary required and shown in the portal, exit rules, leaving then relieved on the day (EXITED, letter emailed, sheet), a moved or cancelled exit's old job does nothing, read-only portal, access ending after 90 days, relieving letter wording | `test_offboarding.py` |
| Salary and TDS: the year's tax at the worked examples (rebate edge, marginal relief, surcharge relief), pro-rating and components, monthly TDS spreading and catch-up, a run month by month (draft rules, held / not held with a reason, unpaid leave and additions, approve books net pay and TDS, pay and payslip emails, challan, register, sheet, portal payslips), opening figures | `test_payroll.py` |
| Pilot feedback and usage report | `test_feedback.py` |
| Google API clients, connected integrations | `test_google_api.py`, `test_integrations.py` |

### Concurrency
| Case | Test |
|---|---|
| Simultaneous invoice creation: distinct numbers, no lost rows | `test_concurrency.py::test_simultaneous_invoices_get_distinct_numbers` |
| One idempotency key sent five times at once: one invoice | `test_concurrency.py::test_one_idempotency_key_creates_one_invoice` |
| Concurrent spreadsheet updates: one edit wins, the rest get 409 | `test_concurrency.py::test_competing_edits_one_wins` |
| Multiple approval attempts: applied once | `test_concurrency.py::test_multiple_approval_attempts_apply_once` |
| Duplicate document uploads: one document, one file in Drive | `test_concurrency.py::test_duplicate_uploads_keep_one_document` |
| Duplicate message delivery: one job, one message | `test_concurrency.py::test_duplicate_webhook_delivery_is_one_message` |
| Duplicate enqueues of one key | `test_jobs.py::test_concurrent_enqueues_of_one_key_make_one_job` |
| Worker retries and competing workers | `test_jobs.py` (backoff, leases, `test_competing_workers_run_each_job_once`), `test_accounting.py` (lost answers, outages) |

### Security
| Control | Test |
|---|---|
| Every route needs a session; no route reaches another organisation | `test_access_control.py` (generated from the OpenAPI schema) |
| Sessions: revocation, idle timeout, device list, sign-out of others | `test_auth.py` |
| Encryption, key rotation, signed state | `test_security.py` |
| Rate limits (in memory and in Redis, shared, failing open), log redaction, error-monitoring privacy | `test_security.py` |
| Security headers, body size limits | `test_health.py` |
| Webhook signatures, tokens never in the sheet | `test_channels_api.py` |
| Error envelope hides internals | `test_errors.py` |

### Reliability
| Feature | Test |
|---|---|
| Backups, restore, permissions, retention, pausing accounting | `test_maintenance.py` |
| Integrity checks (rows, references, totals) | `test_maintenance.py`, `test_spreadsheet_provisioning.py` |
| Job monitoring, retry, `/health/jobs` | `test_maintenance.py` |
| Housekeeping | `test_maintenance.py` |
| Migrations apply to an empty database | `test_migrations.py` |

## Not covered by automated tests
- **Real provider APIs.** Google, Slack, Meta, Xero and Claude are faked. The manual checklist below is the live test.
- **The deployment.** CI builds the Render image; the running service is checked with the manual checklist.
- **Load.** The Sheets API quota (per user per minute) is the expected limit, before the server.

## Manual checklist

Run it locally after [setup.md](setup.md) Part A, and again on production after Part B. Tick each line only when you saw the result. Note anything that fails with the time and, if shown, the reference (request ID); `uv run` logs locally, Render → **Logs** on production.

**1. Sign-in and organisation**
- [ ] Sign in with Google → onboarding opens.
- [ ] Create the organisation (currency, time zone).
- [ ] Connect Google Drive (tick the Drive permission) → connected.
- [ ] Create the spreadsheet → **Ready**. In Drive: folder "Datadensity office — {name}" with "Datadensity office Finance DB" and its tabs.

**2. Records**
- [ ] Contacts: add a customer and a vendor. Add the same customer again → duplicate warning.
- [ ] Invoices: create one with two lines and tax → totals match a calculator. The row appears in the Invoices tab.
- [ ] Approve it, mark it sent, record a part payment, then the rest → status Paid.
- [ ] Expenses: create one for the vendor → approve → mark paid.
- [ ] Settings → Invoice details: fill in legal name, address, GSTIN, bank or UPI → Saved. A wrong GSTIN is refused.
- [ ] Invoice page → Download PDF: a file named after the invoice number; "TAX INVOICE" with your details, the customer, lines, totals and amount in words. A draft shows a DRAFT watermark.
- [ ] AuditLog tab has a row for each change.

**2a. Banking**
- [ ] Banking → Add account: "HDFC Current" (bank, opening balance as of today) → it becomes the default. Add "Cash" (cash).
- [ ] Record a payment on an invoice → "Received into" shows HDFC → the HDFC passbook has the receipt and the balance went up. The invoice lists it under Payments received.
- [ ] Void that receipt → the invoice's balance due goes back up; the line stays, struck through.
- [ ] Expense → Mark as paid from Cash → the Cash balance goes down. Mark as unpaid → the payment is voided.
- [ ] New expense with "Already paid" → "Paid from" appears.
- [ ] Transfer 5,000 from HDFC to Cash → both balances change; voiding one side voids both.
- [ ] New entry → Money in "Owner's capital" → the balance goes up.
- [ ] Dashboard shows Bank & cash with the same balances. The sheet has BankAccounts and BankTransactions tabs.
- [ ] Copilot: "Received 25000 from <customer> into HDFC" → payment draft for the right invoice → Record payment. "What's our bank balance?" → the balances.

**2b. People (HR onboarding)**
- [ ] Integrations → Gmail: reconnect once and allow sending (the new `gmail.send` permission).
- [ ] Settings → HR: the starting template shows with a note to have it reviewed; set the signatory → Saved.
- [ ] People → Add employee: name, role, personal email and salary → "Emailed to <address>", a link with Copy and an expiry 24 hours ahead. A member does not see People.
- [ ] That inbox has "Your onboarding at <company>" with a **Fill in my details** button; the form opens with the email already filled in (D-053).
- [ ] Disconnect Gmail, add another employee → "The email wasn't sent: Connect Gmail…" and the link still shows to copy. Reconnect Gmail.
- [ ] Open the link in a private window (or on a phone): the company name, role, and the policies. Accept is greyed until you scroll to the end.
- [ ] Submit with a wrong Aadhaar (e.g. 1234 5678 9012) → marked under the field. Fix it, add photo, PAN and Aadhaar front → Welcome aboard with the employee code.
- [ ] Open the link again → "This link can't be used".
- [ ] Within a minute the personal email has the welcome email with the joining letter PDF (policies as Annexure A) and the E-ID card PNG.
- [ ] The employee page: details, documents (images and PDFs show), the E-ID card, Welcome email "Sent". Edit the role → the card shows the new role.
- [ ] Drive: HR / <code> <name> holds the uploads, the card and the letter. The Employees tab shows the row; AuditLog shows "(private)" for personal fields.
- [ ] Add another employee, wait for the link to expire (or press Email a new link) → a new email arrives; the old link stops working.

**2c. Employee portal and reimbursements**
- [ ] The sidebar shows Finance and HR groups. Collapse one, reload → it stays collapsed. Open a page inside it → it opens.
- [ ] Open `/portal` in a private window. Sign in with the employee code and PIN from onboarding → name, details, ID card, joining letter.
- [ ] A wrong PIN 5 times → "Too many wrong PINs". The employee page shows the portal locked. Press PIN reset link, open it, set a new PIN → sign in works.
- [ ] Change PIN in the portal → other browsers signed in as the employee are signed out.
- [ ] New claim with a receipt photo → it shows "Waiting". New claim without a receipt and a short reason → refused; a longer reason → sent. Withdraw one.
- [ ] The overview and sidebar show the waiting count. HR → Reimbursements → open the claim: the receipt shows. Approve → an approved expense with the claim number exists under Expenses.
- [ ] Pay from HDFC → the passbook shows the payment and the claim reads Paid in the portal. The employee received "approved" and "has been paid" emails.
- [ ] Reject another claim with a reason → the portal shows the reason; the email says "was not approved".
- [ ] Sheets: the Reimbursements tab shows each claim's status. Drive: the receipt sits in the employee's folder.

**2d. Salary and offboarding**
- [ ] People → Add employee: the salary is required; the hint shows the yearly figure. An existing employee without one: Edit → Salary → save.
- [ ] Download the joining letter: the last page is Annexure B with the monthly and yearly gross. The portal shows the monthly gross.
- [ ] Open an employee → Offboard…: reason Resigned, resigned on a past date, last working day in two weeks → the panel says Leaving, the list shows "last day …". Preview letter opens the relieving letter.
- [ ] Change the last day to yesterday → within a minute the status is Left, the relieving letter is in their Drive folder and in their inbox.
- [ ] In the portal: a notice about the last day, no New claim, Relieving letter downloads; old claims still show.
- [ ] Owner side: their waiting claim can still be approved and paid.
- [ ] Another employee: Offboard… with a future day, then Cancel exit → Active again; nothing is sent on that day.

**2e. Salary and TDS**
- [ ] Settings → HR: Basic 50, HRA 20, Special shows 30%. Change and save; change back.
- [ ] An employee with a joining date and salary (e.g. 3,00,000 a month) → their page → Earlier this tax year → Add a previous employer's salary and TDS if any.
- [ ] HR → Payroll → Start <month> → each employee with paid days, gross, TDS and status. Anyone left out is listed with the reason.
- [ ] Edit a payslip: 2 unpaid days and a 10,000 bonus → gross changes. TDS → Don't hold without a reason → refused; with a reason → "TDS not held", the worked-out amount still shown.
- [ ] Approve → Expenses has "Salaries for <month>: net pay" and, if TDS was held, "TDS on salaries…" (both Salaries and benefits).
- [ ] Mark salaries paid from HDFC → the passbook shows it; each employee gets "Your payslip for <month>" with the PDF; the payslip is in their Drive folder; the portal lists it.
- [ ] Record challan with a BSR code and serial → the TDS expense reads paid; the runs list says Deposited.
- [ ] Next month → the employee whose TDS was not held gets more TDS this month. TDS register → months held / not held per employee, the reason, the challan.

**3. Documents and AI**
- [ ] Documents: upload a real PDF bill → status moves to "needs review" within a minute.
- [ ] The document page shows the extracted fields; uncertain fields are marked.
- [ ] Create the expense from it → the expense links to the document and back.
- [ ] Upload the same file again → refused as a duplicate.
- [ ] Upload a photo of a receipt (JPEG/PNG).

**4. Copilot**
- [ ] "Create an invoice for <customer> for 5,000 plus 18% GST due in 15 days" → a draft card with the right totals → Confirm → the invoice exists.
- [ ] "Record 450 for an Uber ride today, paid" → expense draft.
- [ ] "What is overdue?" and "How much do we owe vendors?" → answers that match the records.
- [ ] In Chrome or Edge: **Speak** → allow the microphone → say a request → words appear in the box → **Stop** → edit if needed → Enter. Try **हिं** too. In Brave or Firefox, pressing **Speak** says which browsers to use.

**5. Approvals and team**
- [ ] Settings → Approvals: turn self-approval off.
- [ ] Invite a second Google account (a test user in Google Cloud) as admin → they sign in and join.
- [ ] Submit a draft invoice → it appears in Approvals for the second person, not as approvable by you.
- [ ] Reject with a reason → back to draft. Submit again, approve → applied.
- [ ] Edit a submitted record's sheet row by hand, then approve → refused as outdated.

**6. Channels**
- [ ] Gmail: Integrations → Channels → Connect Gmail. Email yourself a PDF invoice → after **Check now** it is in Documents and the Inbox. Both ways count: from another address, or from the mailbox to itself (Gmail marks it Sent and Inbox). Mail sent only to others is never read.
- [ ] Invoice in the email body: email yourself "Your order #1" with the text "Tax invoice 1, order total Rs. 2,75,000" and no attachment → **Check now** → Documents shows "Email - Your order 1.pdf".
- [ ] Company memory: Integrations → Company memory shows **Past email** importing, then complete, and none of it in Documents or the Inbox. Ask the Copilot about an email from two years ago.
- [ ] WhatsApp chat: on a phone, open a chat → **Export chat** → without media → add the file with **Add a WhatsApp chat**. Ask the Copilot about something in it.
- [ ] Email amounts. Copilot: "invoices over 2.5 lakh from my email" lists the emailed invoices above that amount, each linking to Gmail. "the email about <something you remember>" finds it by meaning when `VOYAGE_API_KEY` is set (Search: "By meaning and words").
- [ ] Copilot chats: ask something, open Banking, come back: the chat is still there (also when you leave before the reply arrives). **New chat**, then open the first chat from **History**; a draft saved earlier shows its link, not **Create draft**. Another member doesn't see your chats.
- [ ] Production only, Slack memory: after **Reconnect** with the new permissions, **Past Slack messages** completes and the app is in the public channels. Ask about something said in a channel: in the app and in a direct message it answers, in a channel it declines.
- [ ] Production only, Slack: Add to Slack. DM the app a bill and "what is overdue?" → filed and answered. An approval request arrives as a DM with buttons; pressing Approve applies it.
- [ ] Production only, WhatsApp: connect the number, link your own number in Settings → Your channels. Send a receipt photo and a question → filed and answered.

**7. Xero** (if set up)
- [ ] Connect Xero, check the accounts and tax rates, turn sync on.
- [ ] Approve an invoice → it appears in Xero as a draft sales invoice with the same number. The Sync log shows it.
- [ ] Cancel a synced draft → deleted in Xero.

**8. Reliability**
- [ ] Spreadsheet: visible tabs are Invoices, Expenses, BankTransactions, BankAccounts, Employees, Customers, Vendors, Documents with a light header and bands; no ids or row hashes show; invoices show the customer name and expenses the vendor name. Rename a customer → its name on invoices follows within a minute.
- [ ] Drive folder: within a minute of a change it has Inbox, Customers, Vendors, Miscellaneous expenses, Other documents and Backups. An uploaded file sits in Inbox; once linked to an expense it moves to Vendors/<vendor> (or Miscellaneous expenses); an approved invoice's PDF appears in Customers/<customer>.
- [ ] Settings → Backups → Back up now → a dated copy in the Drive folder.
- [x] Restore a backup (owner, type RESTORE) → the old sheet is renamed "(replaced …)" and kept as a "Before a restore" row; restoring that row undoes it.
- [ ] Settings → Spreadsheet check → Check now → no problems. Change a total in the sheet by hand → the check reports it.
- [ ] Settings → Background work shows no failed jobs.
- [ ] Send feedback (bottom of the sidebar) → `uv run python -m app.cli feedback` shows it.
- [ ] Settings → Signed-in devices: sign out everywhere else from a second browser.
