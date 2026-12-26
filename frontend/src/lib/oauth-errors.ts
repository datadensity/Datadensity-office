/** Messages for `?error=` codes the backend's OAuth and install callbacks redirect with. */
const MESSAGES: Record<string, string> = {
  access_denied: "Google sign-in was cancelled.",
  state_mismatch: "The sign-in link expired or was already used. Please try again.",
  email_unverified: "Your Google account's email address is not verified.",
  wrong_account:
    "That was a different Google account. Connect the same account you signed in with.",
  scope_denied:
    "Datadensity office needs permission to create files in your Google Drive. Tick the Drive permission and try again.",
  no_refresh_token: "Google did not grant offline access. Please try again.",
  session_required: "Your session ended. Sign in and try again.",
  oauth_failed: "Something went wrong talking to Google. Please try again.",
  // Channels (Phase 8)
  slack_denied: "The Slack install was cancelled.",
  slack_state: "The Slack install link expired. Please try again.",
  slack_failed: "Slack didn't complete the install. Please try again.",
  channel_account_in_use: "That account is already connected to another organisation.",
  permission_denied: "Only owners and admins can connect channels.",
  gmail_connected_by_other:
    "Another person's mailbox is connected. Use “Use my mailbox instead” to replace it.",
  conflict: "This channel is not configured on the server yet. See docs/setup.",
  // Accounting software (Phase 10)
  xero_denied: "Connecting Xero was cancelled.",
  xero_state: "The Xero connect link expired. Please try again.",
  xero_failed: "Xero didn't complete the connection. Please try again.",
  xero_conflict: "Xero is not configured on the server yet. See docs/setup.md.",
  xero_permission_denied: "Only owners and admins can connect accounting software.",
  accounting_tenant_in_use:
    "That Xero organisation is already connected to another Datadensity office organisation.",
};

export function oauthErrorMessage(code: string | null): string | null {
  if (!code) return null;
  return MESSAGES[code] ?? MESSAGES.oauth_failed;
}
