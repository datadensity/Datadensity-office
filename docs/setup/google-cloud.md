# Google Cloud setup

One-time setup of the Google Cloud project that LedgerPilot uses for sign-in (Phase 2) and for Sheets / Drive storage (Phase 3). Done by the project owner in their own Google account. Takes about 15 minutes.

> Google renames Console menus from time to time. If a label below doesn't match, search for it in the Console's top search bar.

## 1. Create the project

1. Open https://console.cloud.google.com and sign in with the Google account that should own the project (ideally a company account, not a personal one).
2. Click the **project picker** (top bar, left) → **New project**.
3. Name: `ledgerpilot-dev`. Organisation / location: your company's, if you have one.
4. **Create**, then make sure the new project is selected in the project picker.

Use a separate project (`ledgerpilot-prod`) for production later, so test users and credentials never mix with real customers.

## 2. Enable the APIs

**APIs & Services → Library**, search for each and click **Enable**:

- [ ] Google Sheets API
- [ ] Google Drive API

(Gmail API is enabled later, in Phase 8.)

## 3. Configure the consent screen (Google Auth Platform)

**APIs & Services → OAuth consent screen** (opens **Google Auth Platform**) → **Get started**.

1. **App information:** App name `LedgerPilot`, user support email: yours.
2. **Audience:** **External**. (Choose Internal only if every user will be in your own Google Workspace; pilot customers won't be.)
3. **Contact information:** your email.
4. Accept the policy → **Create**.

Then, in the Google Auth Platform menu:

- **Audience → Test users → Add users:** add every Google account that will sign in during development (yours, teammates'). Maximum 100. Accounts not on this list will be refused while the app is in *Testing*.
- **Data access → Add or remove scopes:** add
  - `openid`
  - `.../auth/userinfo.email`
  - `.../auth/userinfo.profile`
  - `.../auth/drive.file`

  `drive.file` only lets LedgerPilot touch files it created itself (its own spreadsheet and document folder), never the rest of the user's Drive. It is a non-sensitive scope, so it avoids Google's heavy security review at launch (plan, Phase 2: "prefer the `drive.file` scope").

## 4. Create the OAuth client

**Google Auth Platform → Clients → Create client**

- Application type: **Web application**
- Name: `LedgerPilot local dev`
- **Authorised JavaScript origins:** `http://localhost:3000`
- **Authorised redirect URIs:** `http://localhost:8000/api/v1/auth/google/callback`

**Create.** A dialog shows the **Client ID** and **Client secret**. Download the JSON or copy both values now (the secret may not be shown again in full).

Production gets its own client later with the real domain (plan §12), e.g. `https://app.<domain>` and `https://api.<domain>/api/v1/auth/google/callback`.

## 5. Put the credentials in the backend

Add the values to `backend/.env` (copied from `.env.example`; git ignores it):

```env
GOOGLE_CLIENT_ID=1234567890-abc.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=GOCSPX-...
GOOGLE_REDIRECT_URI=http://localhost:8000/api/v1/auth/google/callback
```

Rules:
- Never commit the secret, paste it into chat or tickets, or put it in the frontend. It lives only in `backend/.env` locally and in the hosting platform's secret store in production.
- If it leaks: **Clients → your client → Add secret**, switch to the new one, then delete the old one.
- Don't commit the downloaded `client_secret_*.json`; `.gitignore` already blocks it, but delete it once the values are in `.env`.

## Things to know

- **Testing mode expires refresh tokens after 7 days.** While the app's publishing status is *Testing*, users will have to reconnect Google weekly. This is expected in development. Moving to *In production* (Audience → Publish app) removes it; with only non-sensitive scopes this needs no Google security review, though Google may ask to verify the app's branding (homepage, privacy policy, domain ownership).
- **Redirect URIs must match exactly:** scheme, host, port, path, and no trailing slash. A mismatch shows `Error 400: redirect_uri_mismatch`.
- **"Access blocked: app has not completed verification"** while testing means the account signing in is not on the test users list.

## Done when

- [ ] Project `ledgerpilot-dev` exists and is selected
- [ ] Sheets API and Drive API enabled
- [ ] Consent screen: External, test users added, 4 scopes added
- [ ] Web client created with the origin and redirect URI above
- [ ] `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` in `backend/.env`
