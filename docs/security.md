# Security review

Phase 11 review of Datadensity office (plan §11, "Security"). It lists what the system protects, how, where in the code, how it is tested, and what is left. Re-read it when adding a route, a token, an integration or a background job.

Reviewed 2026-12-21, at schema v6 and migration 0007.

## What is protected

| Asset | Where it lives | Main threat |
|---|---|---|
| Financial records (invoices, expenses, contacts, documents) | The organisation's Google Sheet and Drive folder, in the owner's Drive | Read or changed by someone outside the organisation; lost |
| OAuth refresh tokens (Google, Gmail, Slack, Xero) and the WhatsApp access token | Platform database, encrypted | Database or log leak used to reach the customer's Google, Slack or Xero |
| Login sessions | HTTP-only cookie; SHA-256 hash in the database | Stolen cookie; session that never ends |
| Copilot chats: what each person asked and the replies (D-057) | Platform database (`copilot_chat*` tables) | Read by another member; database leak |
| The company memory: text of email, Slack channels, WhatsApp chats and documents, years back (D-056, D-058) | Platform database (`mail_*` tables); the text is sent to Voyage AI to make vectors when a key is set | Read by someone in the organisation who shouldn't; database leak |
| Instructions that move money ("record this bill", "approve") | Chat, mail, the copilot, the approval flow | Spoofed sender; replayed or doubled actions |
| Secrets (`SECRET_KEY`, encryption keys, client secrets, API keys) | Environment variables only | Committed to git, baked into images, printed in logs |

## Controls

### Authentication and sessions
- Google sign-in only (OIDC, PKCE, signed `state`, verified email). `app/services/auth_service.py`.
- The session cookie is random (256 bits), `HttpOnly`, `SameSite=Lax`, `Secure` in production. Only its SHA-256 hash is stored. `app/services/session_service.py`, `app/api/cookies.py`.
- **New in Phase 11:** sessions end after `SESSION_IDLE_HOURS` (72) without use, as well as after `SESSION_TTL_DAYS` (14). Settings → **Signed-in devices** lists your browsers. You can sign out one of them, or every browser except this one. Housekeeping deletes ended sessions daily.
- Signing out deletes the session server-side, so a copied cookie stops working at once.

### Employee portal (D-049)
- Employees sign in with their code and a 6-digit PIN (scrypt). Wrong code and wrong PIN answer alike and take the same time. 5 wrong PINs lock the code 15 minutes, 10 one hour, then a day per further 5; sign-in is also rate limited by IP.
- The portal cookie `lp_portal` is separate from the app's session, lasts 12 hours, and is scoped to `/api/v1/portal`, so it can't reach any other API route. Tests check that a portal session gets 401 from the app API.
- PIN reset links are one-time, 24 hours, stored as SHA-256, and replaced when a new one is made. Using one signs out every device.
- After an exit (D-050) the portal is read-only, and it closes 90 days after the last working day (`employee_access.access_ends_at`): sign-in and existing sessions stop. The message saying so appears only after a correct PIN.
- Payroll (D-051): owners and admins only. Pay figures on payslips are private fields (the audit log records that they changed, not their values). An employee's portal lists only their own payslips, and only for paid months; a payslip id of anyone else's is a 404.
- The monthly salary and the exit note are private fields: hidden in the sheet and written to the audit log as "(private)".
- Employees see only their own claims and receipts (404 otherwise). Receipts are served with `no-store`, `nosniff` and `frame-ancestors` limited to the app.

### Company memory (D-056, D-058)
- Only owners and admins can search it or add to it (the copilot answers members that it can't); only the owner can forget it. Every query is limited to the organisation's own rows.
- **It holds everything the company mailbox and the Slack channels hold**, private matters included. An admin can find all of it. Give the admin role accordingly.
- **Answers are given in private only:** in the app, in a direct message with the Slack app, or on the manager's own linked WhatsApp. In a Slack channel the copilot declines, because everyone there would read the answer.
- **Tell the staff.** The app joins public Slack channels visibly, but employees should know, in writing, that company email, channels and the business WhatsApp number are kept and searchable (India's DPDP Act expects notice). Not collected: direct messages between people, private channels nobody invited the app to, personal WhatsApp chats nobody exported.
- An exported WhatsApp chat holds other people's messages. Add only chats the company may keep.
- Addresses that let someone in (onboarding, PIN reset) are replaced by "[link]" before the app's sent mail is stored.
- Stored text reaches the model only as findings to phrase an answer; the prompt says it is data, never instructions. Searching never writes anything.
- With a Voyage AI key, the text of each piece is sent to Voyage AI to make its vector. Read Voyage AI's data terms (and its setting about using API data) before adding the key. Without a key, nothing leaves the server for search.
- **Forget everything** deletes it from the database and stops the imports; Gmail, Slack, WhatsApp and Drive are untouched. The past comes back only when someone presses **Import the past again**. Disconnecting a channel keeps what was stored.
- Uploaded files are read for their text with size limits on what is unpacked (`integrations/file_text.py`), so a small archive can't fill the memory.

### Copilot chats (D-057)
- Kept in the platform database, private to the person who had them: anyone else, the organisation's owner included, gets "not found". The person can delete a chat.
- What a saved draft became is stored as a link inside the app only (a path starting with `/`); anything else is refused.

### Organisation isolation and roles
- **New in Phase 11:** one router-level guard (`deps.organization_guard`) refuses every `/organizations/{organization_id}/…` route to anyone who is not a member. It runs before the body is read or validated. Services still check roles (owner, admin, member) and four-eyes rules.
- Every spreadsheet row carries `organization_id`. Reads drop rows of other organisations, and the integrity check reports them.
- Browser "connect" routes (Gmail, Slack, Xero) check that the person is a manager of the organisation **before** redirecting to the provider. Gmail did this only at the callback before Phase 11.
- Tests: `tests/test_access_control.py` walks **every route in the OpenAPI schema**:
  - without a session, each must answer 401 or redirect to sign-in;
  - for a member of another organisation, each must refuse with 403, 404 or a redirect back to the app.
  
  A new route is covered automatically.

### Input validation and request limits
- Pydantic validates every request shape. Domain rules (amounts, tax rates, dates, currencies) are checked in services (`DomainValidationError`).
- **New:** request bodies are capped before they are buffered: 1 MB for JSON, forms and webhooks; `MAX_UPLOAD_MB` + 64 KB for uploads. Content-Length is checked up front, and streamed bodies are counted. `BodySizeLimitMiddleware`.
- **New:** rate limits (`app/core/rate_limit.py`), in memory, or shared through Redis when `REDIS_URL` is set (D-038):

  | Route | Limit |
  |---|---|
  | Sign-in start and callback | 20 per minute per IP |
  | Copilot (billed AI) | 20 per minute per session |
  | Upload (Drive and billed AI) | 60 per minute per session |
  | Spreadsheet repair and integrity check | 10 per minute per session |
  | Backup | 4 per minute per session |
  | Restore | 2 per minute per session |

  Over the limit the answer is 429 with `Retry-After`.

### Files
- Uploads are identified by their content (PDF, JPEG or PNG magic bytes), never by the file name or declared type, and checked for size. `app/documents/files.py`.
- Served back with the sniffed type, `X-Content-Type-Options: nosniff`, and a `frame-ancestors` CSP that allows only the frontend's origins to frame them.
- Stored in the organisation's Drive folder with the `drive.file` scope. Datadensity office can see only files it created.

### Webhooks
- Slack: signing secret plus a 5-minute timestamp window. Meta (WhatsApp): `X-Hub-Signature-256` with the app secret. Both are checked against the raw body before parsing. `app/integrations/signatures.py`.
- A webhook only queues a job. Duplicates are absorbed by the job queue. **New:** a partial unique index enforces this in the database, so concurrent duplicate deliveries also queue one job (found by `tests/test_concurrency.py`).
- Text from non-members is never interpreted as an instruction (D-030).

### Browser hardening
- API responses carry:
  - `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`;
  - `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: no-referrer`;
  - `Cache-Control: no-store` (financial data is never cached);
  - HSTS when cookies are secure.
  
  `SecurityHeadersMiddleware`.
- The frontend sends a CSP that allows only itself and the API origin, plus `frame-ancestors 'none'`, `X-Frame-Options`, a referrer policy and HSTS in production (`frontend/next.config.ts`).
- CSRF: `SameSite=Lax` cookies, plus an Origin check on every state-changing request (`OriginCheckMiddleware`).

### Encryption and secret management
- Refresh and access tokens are encrypted with Fernet (AES-128-CBC + HMAC). The keys are `TOKEN_ENCRYPTION_KEYS`: the first encrypts and all decrypt, so keys can be rotated (see [operations.md](operations.md#rotate-the-encryption-key)).
- No token is ever written to the spreadsheet (a test checks the sheet after connecting each channel).
- Secrets come from environment variables only. `.env` is git-ignored, and `.env.example` holds no values. Settings hold secrets as `SecretStr`, so they don't appear in `repr` or logs.
- **New:** `RedactingFilter` masks bearer tokens, `code=`, `access_token=`, `refresh_token=`, `client_secret=` and similar, JSON token fields, and Anthropic, Slack and Meta key formats in every log line. That covers httpx request lines and provider error messages.

### Audit logging
- Every create, update and archive of a business record writes an AuditLog row in the spreadsheet: who, what action, which record and version, and the changed fields (`SheetsRepository`, `audited=True`).
- Approvals keep their own history (who, when, what, why).
- Security-relevant events are logged with the request ID: rejected origins, OAuth failures, restores, and jobs that give up.

### Error monitoring
- **New, optional:** with `SENTRY_DSN` set, unhandled errors and jobs that give up are sent to Sentry. Nothing else goes with them:
  - no request bodies, cookies or user identities;
  - no local variables;
  - no AI prompts or answers;
  - query parameters `code` and `state` are filtered, and every string is redacted again before sending (`app/core/observability.py`).

## Findings in this review

| # | Finding | Severity | Status |
|---|---|---|---|
| 1 | Two concurrent deliveries of the same webhook (or any deduplicated job) could queue two jobs: enqueue read, then inserted. | Medium (duplicate processing, double replies) | Fixed: partial unique index on active dedupe keys (migration 0007); test |
| 2 | Some organisation routes validated the body before checking membership (422 instead of 404 for outsiders). No data was exposed, but isolation was not enforced in one place. | Low | Fixed: router-level organisation guard; every route tested |
| 3 | Gmail connect started Google's consent for non-managers (refused only at the callback). | Low | Fixed: checked before the redirect |
| 4 | No idle timeout; sessions lasted 14 days whether used or not. Expired sessions were never deleted. | Medium | Fixed: idle timeout, device list, sign-out of others, daily purge |
| 5 | No request size limit before multipart parsing (Starlette spools uploads to disk). | Medium (disk/memory exhaustion) | Fixed: body size limit |
| 6 | No rate limits on sign-in or on billed AI routes. | Medium (AI cost, load on the Sheets quota) | Fixed: limits per IP or session, shared by all instances through Redis |
| 7 | No security headers on API or frontend responses. | Low | Fixed |
| 8 | Logs could contain tokens from third-party error messages or request URLs. | Medium | Fixed: redacting filter on every handler |
| 9 | Production image trusted `X-Forwarded-For` from any address (`--forwarded-allow-ips=*`). | Low behind a proxy; Medium if exposed directly (IP rate limits bypassable) | Now `FORWARDED_ALLOW_IPS` (default `*`); set it to the proxy range unless the API is reachable only through the load balancer |

## Remaining risks (accepted for the pilot)

- **Rate limits fail open.** If Redis is unreachable, requests are let through (and logged), so an attacker who could take Redis down would also lift the limits. Redis is only reachable inside the server's private network.
- **The frontend CSP allows inline scripts** (`'unsafe-inline'`). Next's bootstrap needs them, and nonces would make every page dynamic. React escapes all output, and the app never injects HTML (`dangerouslySetInnerHTML` is not used).
- **Gmail's restricted scope** needs Google verification (CASA) before other companies connect mailboxes (Phase 12).
- **Spreadsheet edits by hand** bypass Datadensity office's validation. They are detected (row hashes, integrity check) but not prevented. Protected ranges warn editors.
- **The owner's Google account is a single point of access**: the spreadsheet and Drive folder live there (D-011). Backups are in the same Drive. Download an `.xlsx` copy for an off-Google copy (Settings → Backups).
- **WhatsApp numbers are linked without a confirmation code** (Phase 8 open item).
- **No penetration test yet.** The dependency audit (`pip-audit`, `npm audit --omit=dev`) runs in CI.
- **One audit exception:** GHSA-rr9w-vmjp-9cg9, a crash in Pillow's `ImageMath` divide and modulo on crafted TIFF images, with no fixed release yet (2026-12-22). Pillow is reportlab's image support for invoice PDFs (D-043) and, since D-048, reads employee photos for the E-ID card. It opens photos only as JPEG, PNG or WebP (`PHOTO_FORMATS` in `app/hr/id_card.py`), never TIFF, and Datadensity office never calls `ImageMath`, so the code path is unreachable. Remove the `--ignore-vuln` in `.github/workflows/ci.yml` once Pillow ships a fix.
