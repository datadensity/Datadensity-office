# WhatsApp setup

The official **WhatsApp Business Platform (Cloud API)** only. LedgerPilot never automates a personal WhatsApp account. Members send bills, photos of receipts and instructions to your business number; approvers can approve or reject from WhatsApp (Phase 8). About 30 minutes, plus Meta's review of the message template. You need a public HTTPS address for the API (see [development.md](../development.md#webhooks-locally)).

## 1. Meta app and number

1. https://developers.facebook.com/apps → **Create app** → use case **Other** → type **Business** → connect your Meta Business portfolio.
2. Add the **WhatsApp** product. **WhatsApp → API Setup** shows a test number (fine for development) or lets you add your own business number.
3. Note the **Phone number ID** (not the phone number itself).

## 2. A permanent access token

Temporary tokens expire in 24 hours. For a lasting one: **Business Settings → Users → System users → Add** (Admin) → **Add assets**: your app and WhatsApp account (full control) → **Generate token** with permissions `whatsapp_business_messaging` and `whatsapp_business_management`. Keep it secret; LedgerPilot stores it encrypted.

## 3. App secret and webhook

1. **App settings → Basic**: copy the **App secret**. Choose any long random **verify token**. In `backend/.env`:

   ```
   WHATSAPP_APP_SECRET=...
   WHATSAPP_VERIFY_TOKEN=...
   PUBLIC_API_URL=https://<your public API address>
   ```

   Restart the backend.
2. **WhatsApp → Configuration → Webhook → Edit**: callback URL `https://<api>/api/v1/webhooks/whatsapp`, verify token as above → **Verify and save**.
3. **Webhook fields** → subscribe to **messages** (this also carries delivery statuses).

## 4. Connect in LedgerPilot

Owner or admin: **Integrations → Channels → WhatsApp** → phone number ID and access token → **Connect WhatsApp**. LedgerPilot checks them with Meta and shows the number's verified name.

Each member links their own number in **Settings → Your channels**. Only linked numbers can give instructions; anyone else can only send documents.

## 5. The approval template (recommended)

WhatsApp allows free-form messages only within **24 hours** of the person's last message. To reach an approver outside that window, LedgerPilot needs an approved template:

**WhatsApp Manager → Message templates → Create** → category **Utility** → name e.g. `approval_request`, language e.g. English (`en`):

- Body: `Approval needed: {{1}}. Submitted by {{2}}.`
- Buttons: two **Quick reply** buttons, `Approve` and `Reject` (in that order).

After Meta approves it, enter the name and language in Integrations → WhatsApp. Without a template, approvers who haven't written in the last 24 hours aren't notified on WhatsApp (they still see the request in the app).

## Using it

- Send a PDF or a photo of a receipt: it is filed in Documents and read. Add a caption or a separate message for an instruction ("record this as travel, paid").
- Questions ("how much do we owe vendors?") are answered in the chat.
- Approvers press Approve or Reject; a rejection from WhatsApp is recorded with the reason "Rejected on WhatsApp."
- Delivery receipts (sent, delivered, read, failed) are recorded for approval notices.
