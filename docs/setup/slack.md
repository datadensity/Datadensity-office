# Slack setup

A Slack app that members message (DM) or mention in a channel, and that sends approvers requests with **Approve** and **Reject** buttons (Phase 8). About 15 minutes. You need a public HTTPS address for the API: your deployment, or a tunnel locally (see [development.md](../development.md#webhooks-locally)).

## 1. Create the app

1. https://api.slack.com/apps → **Create New App** → **From scratch**. Name `LedgerPilot`; pick a development workspace.
2. **Basic Information → App Credentials**: copy **Client ID**, **Client Secret** and **Signing Secret** into `backend/.env`:

   ```
   SLACK_CLIENT_ID=...
   SLACK_CLIENT_SECRET=...
   SLACK_SIGNING_SECRET=...
   PUBLIC_API_URL=https://<your public API address>
   ```

   Restart the backend. **Integrations → Channels** then shows Slack as available, and its **Addresses for the Slack and Meta app settings** list gives the exact URLs for the next steps.

## 2. OAuth & Permissions

- **Redirect URLs** → add `https://<api>/api/v1/integrations/slack/callback`.
- **Bot Token Scopes** (LedgerPilot asks for these at install): `app_mentions:read`, `chat:write`, `files:read`, `im:history`, `im:read`, `im:write`, `users:read`, `users:read.email`.

## 3. Event Subscriptions

**Enable Events** → Request URL `https://<api>/api/v1/webhooks/slack/events` (Slack checks it at once; the backend must be running).
**Subscribe to bot events**: `app_mention`, `message.im`. **Save**.

## 4. Interactivity

**Interactivity & Shortcuts** → On → Request URL `https://<api>/api/v1/webhooks/slack/interactions`. **Save**.

## 5. Let people DM the app

**App Home → Show Tabs** → enable **Messages Tab** and tick *Allow users to send Slash commands and messages from the messages tab*.

## 6. Install

In LedgerPilot as an owner or admin: **Integrations → Channels → Add to Slack** → choose the workspace → **Allow**.

## Using it

- **Members are matched by email:** a Slack user whose profile email is a member's LedgerPilot email is that member. Anyone else can only send documents; their text is never read as an instruction.
- DM the app a bill (PDF, JPEG, PNG) or an instruction ("record 450 for an Uber ride today"), or mention it in a channel (`@LedgerPilot what is overdue?`). Answers come back in the DM or in a thread.
- When something is submitted for approval, each approver gets a DM with Approve / Reject (Reject asks for a reason). The decision goes through the same rules as the web app, and the message is updated with the outcome.
- For other workspaces (customers), enable **Manage Distribution** on the app.
