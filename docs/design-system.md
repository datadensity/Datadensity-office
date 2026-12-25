# Design system

Tight, quiet, precise. Black does the work; orange marks what matters. Tokens live in `frontend/src/app/globals.css` (`@theme`) and are used as Tailwind classes (`bg-surface`, `text-muted`, `border-line`, `text-accent`, …).

## Principles

1. **Square corners only.** The Tailwind radius scale is removed and a base rule sets `border-radius: 0`. Never add `rounded-*` or inline radii.
2. **Hairlines, not boxes.** Structure comes from 1px borders (`border-line`) and spacing. No shadows, no gradients, no glow.
3. **One accent.** Orange is for the primary action, the active nav item, focus rings and eyebrows. If more than one or two things on a screen are orange, something is wrong.
4. **Generous spacing, small type.** Big headings, small labels, lots of air. Content max width `max-w-6xl`.
5. **Labels are uppercase, small, wide-tracked** (`text-[11px] uppercase tracking-[0.18em] text-muted`).

## Colour

| Token | Value | Use |
|---|---|---|
| `ink` | `#000000` | Page background |
| `surface` | `#0a0a0a` | Panels, cards |
| `raised` | `#111111` | Active / hovered rows |
| `line` | `#1c1c1c` | Default borders, dividers |
| `line-strong` | `#2c2c2c` | Input and secondary-button borders |
| `fg` | `#ededed` | Primary text |
| `muted` | `#8a8a8a` | Secondary text, labels |
| `faint` | `#4d4d4d` | Hints, indices, disabled |
| `accent` | `#ff6a00` | Primary actions, active state, focus |
| `accent-hover` | `#ff8533` | Hover on accent |
| `accent-soft` | `#ff6a001a` | Accent tint backgrounds (sparingly) |
| `positive` | `#3ccf6e` | Success, paid, healthy |
| `negative` | `#ff4d3d` | Errors, overdue, failed |

## Typography

- **Typeface:** Roboto (Google Fonts via `next/font`, weights 300/400/500/700, CSS variable `--font-roboto`) for everything (D-017).
- **Weight:** body 400; headings (`h1`–`h3`) 500 with `-0.015em` tracking; brand mark 700. Use 300 sparingly for large figures. Labels stay 400 uppercase with wide tracking.
- **Scale:** headings `text-3xl`/`text-4xl`; body `14px`; secondary `13px`; labels `11px` uppercase; micro `10px`.
- Figures use `tabular-nums` so columns line up.

## Components (`frontend/src/components/ui/`)

| Component | Notes |
|---|---|
| `Button` / `ButtonLink` | `primary` (orange fill, black text), `secondary` (hairline border), `ghost` (text only). Height 36px. |
| `Panel` | Bordered block with optional uppercase title bar and action slot. |
| `Stat` | Headline figure. Place several in `grid gap-px bg-line border border-line` to get 1px dividers. |
| `Badge` | Outlined status tag: `neutral`, `accent`, `positive`, `negative`. |
| `PageHeader` | Eyebrow, title, description, actions; bottom hairline. |
| `EmptyState` | Dashed outline, short orange rule, title, description, optional action. |
| `Table` / `Th` / `Td` / `Tr` | Hairline table; uppercase 10px headers; `align="right"` for figures (tabular numerals). The row's main link goes in its first cell. |
| `Segmented` | Mutually exclusive filters or tabs; the active one gets a raised background and an orange underline. |
| `Field` / `Input` / `Select` / `Textarea` | Label above (11px uppercase), hint or error below. 40px controls, orange focus border. |
| `BackLink` | "← Section" link above a detail page's header. |

Finance components (`frontend/src/components/finance/`): `Money` (formats decimal strings, never floats), `StatusBadge` (one tone per status: awaiting approval and part paid orange, paid/approved green, overdue red), `LineEditor` (editable lines with an exact live total), `LinesTable` (read-only document layout), `DuplicateWarning` (matches, reasons, "save anyway"), `ApiErrorAlert` (turns error codes into words and a next step).

Document components (`frontend/src/components/documents/`): `UploadZone` (dashed drop area with the orange rule; per-file result list, duplicates link to the original), `ProcessingBadge` (queued neutral, reading / needs review / retrying orange, recorded green, failed red), `SourceDocumentNote` (orange left rule above a pre-filled form), `SourceDocumentLink` (on record pages).

Copilot (`app/(app)/copilot/_components/`): a single column, 4xl max. The person's messages are right-aligned blocks with a hairline border. Replies carry an orange left rule. A draft is a card with an orange left rule: title and total, four facts, lines, then square-marked lists (problems in red, the backend's decisions in grey) and Confirm. Answers show figures as a hairline grid (label · currency, then the amount) above a standard table whose first cell links to the record. Example prompts sit in a 1px-gap grid before the first message.

Approvals (`app/(app)/approvals/`): the list is a standard table (request, submitted by, date, status, amount) under a Segmented filter: Waiting, Approved, Rejected, Not applied, History. Outside Waiting, the date column shows when the request was decided and by whom (hover for the reason). The review page follows the document page's pattern: actions in the header (Edit, Reject, Approve; Retry when not applied). One alert under the header says the state in words. Main column: proposed operation (one sentence, the record's name in orange), transaction details (facts plus `LinesTable`), source (document link, a confidence badge, what the AI was unsure about, differences as red square marks). Side column: checks (orange square marks for warnings, grey for notes, then "Missing"), request facts, and history as a hairline timeline, newest first. Rejecting opens an inline panel with a required reason. `ApprovalStatusBadge`: waiting and applying orange, approved/done green, failed and rejected red, withdrawn and outdated grey. Record pages show a small "Approval" panel with the latest request and a "Review request" button.

Settings: "Approvals" panel (two Segmented controls the owner can change; read-only text for others) and "Team" panel (members with role select for the owner, Remove/Leave as ghost buttons, invitations with Revoke, invite form).

Inbox (`app/(app)/inbox/`): a standard table under a Segmented filter (Needs you, All, Ignored). Under Needs you, a second table titled "Documents to review" (11px uppercase label) lists uploads waiting for a person. The "From" column puts the channel as a small uppercase grey tag above the sender's name. The "Message" column shows the subject or first line, with the one-line summary of what Datadensity office did in grey beneath. `MessageStatusBadge`: needs you and reading orange, handled green, failed red, ignored and queued grey. The message page follows the review-page pattern: Dismiss / Process again in the header. Main column: the message (facts, text in pre-wrap, attachments with "Filed in Documents" or the reason not), then "Proposed" holding the same `DraftCard` the copilot uses. Side column: "What Datadensity office did" (summary, the reply it sent as a quote with a grey left rule, a note for outside senders), then the documents with their badges. `DraftCard` lives in `components/copilot/` and takes `onSaved`.

Integrations → Channels: one hairline-divided list, one row per channel (name, badge: Connected green, Needs attention red, Not connected / Not configured grey), a one-line description or the account and last check, and buttons on the right (Connect Gmail, Add to Slack, Check now, Disconnect). WhatsApp's form opens under its row with a 2px grey left rule. The webhook addresses for the Slack and Meta consoles sit in a closed `<details>` in monospace. Settings → "Your channels" lets members link their own WhatsApp number and shows whether Slack is linked.

Overview (`app/(app)/dashboard/`): four `Stat`s in a 1px grid (invoiced revenue, outstanding, expenses, pending approvals), each with a grey hint holding the second figure. Other currencies follow as a table. Below that, two columns: "Recent activity" (2/3) is a hairline list with a small uppercase grey kind label (Invoice, Approval…), the title as the link, the detail and a relative time ("3 hours ago", full date on hover), and the amount right-aligned. The right column holds "Waiting for you" (three rows; the count is orange when non-zero) and "Get started", which disappears when every step is done.

Sidebar: a count for Approvals and Inbox sits right-aligned in a small orange-outlined square box; nothing shows at zero.

Expenses: the list has a Receipt column ("■ View" in orange, or "None" in grey). The expense page shows a "Receipt" panel under Approval: the PDF or image at 420px, then the file name linking to the document. `DocumentPreview` (`components/documents/`) is shared with the document page.

Settings → Permissions: a compact table, one row per capability and one column per role. The viewer's role is in orange, an allowed cell is a green "■" and a disallowed one a grey "—". Integrations → "Google account" (was Storage) and "Accounting software".

Accounting (Phase 10): Integrations → "Accounting software" uses the Channels row pattern. Xero's row has a badge (Syncing green, Connected · syncing off orange, Needs attention red, Not configured grey), the Xero organisation and last sync, and buttons (Connect Xero, Sync now, Reconnect, Disconnect). QuickBooks Online and TallyPrime follow as grey "Later" rows. Managers see the settings form under the row with a 2px grey left rule: Syncing and Post as as `Segmented` controls with an uppercase label (`Choice`), account `Select`s, a date, category accounts, and a read-only tax-rate table. A "Sync log" panel (All / Failed) lists record, number in Xero, status and last change, with the reason in red under the record and Retry as a ghost button. `SyncBadge` (`components/accounting/`): Sending orange, In the books green, Failed red, Voided grey. Invoice and expense pages show a small panel named after the provider with the badge, the number there and the reason, once a record was sent.

Reliability (Phase 11), all in Settings:
- **Signed-in devices** (everyone, right column): a hairline-divided list. Each row has the device ("Chrome on Windows") with "This browser" as a small orange uppercase tag on the current one, and "Active 2 hours ago · signed in 3 days ago" in grey. Other devices have Sign out as a ghost button. A grey note gives the idle and total limits, and a full-width secondary button reads "Sign out everywhere else".
- **Backups** (managers, once a spreadsheet exists): "Back up now" in the panel's action slot. A grey line explains where copies go, next to an "Automatic backups" `Segmented` (Weekly / Off). The table lists the backup (orange link to the copy, file name in grey), when it was made, and Download plus, for the owner only, Restore. Restore opens an inline confirmation with a red 2px left rule: the question, three square-marked consequences in grey, then "Restore this backup" and Cancel. A footnote links the xlsx download of the live sheet.
- **Spreadsheet check** (managers): "Check now" in the action slot. One line: a green or red ■, "No problems found" or "3 problems found", and "· checked 5 hours ago" in grey. Problems are a table (tab, row, problem) with a grey note on how to fix them.
- **Background work** (managers): three figures in a 1px grid (Waiting, Running, Failed today; the last one red when non-zero). When work is late, a red alert says so in words. Failed jobs are a table: the job in words with the error in red beneath, when, and Retry.
- **Error screens:** `app/(app)/error.tsx` keeps the sidebar and shows a bordered block: "Something went wrong" as a red uppercase label, "This screen could not be shown.", "Nothing you saved is lost.", Try again and Back to overview, and the server's reference in small monospace. `app/global-error.tsx` (the root layout failed) centres "Datadensity office" in orange, "Something went wrong." and Try again on the bare black page. No stack traces.

Feedback (Phase 12): "Send feedback" sits above "Sign out" at the foot of the sidebar, in the same small uppercase grey style. It opens a native `<dialog>` (Escape closes it; the backdrop darkens to 70 % black). The dialog is a 32rem square panel with a hairline border: a short orange rule, the title and one grey line, then a `Segmented` for the kind (Problem, AI got it wrong, Idea, Other) and a message `Textarea` whose placeholder changes with the kind. Cancel and Send sit bottom right. After sending, a green alert thanks the person and the button becomes Close.

Document review page: original on the left (2/5), work on the right (3/5) in this order — next step, checks, what the document says, attach to existing. Checks use a left rule by severity: red "Problem", orange "Decide", grey "Check". Fields the checks flag are shown in orange with a small square mark — never a dot.

## Interaction

- Transitions: colour only, 150ms. No movement or scaling.
- Focus: `1px solid accent`, 2px offset, on every interactive element.
- Disabled: 40% opacity, `not-allowed` cursor.
