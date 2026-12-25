import Link from "next/link";
import { Alert } from "@/components/ui/alert";
import { errorCode } from "@/lib/api/errors";

const STORAGE_HELP: Record<string, string> = {
  spreadsheet_missing: "Create your finance spreadsheet first.",
  spreadsheet_needs_repair:
    "Your finance spreadsheet needs a quick repair after an update. Nothing is lost.",
  owner_not_connected: "The organisation owner needs to connect Google Drive.",
  google_reauth_required: "Google access has expired. The owner needs to reconnect Google Drive.",
};

const MESSAGES: Record<string, string> = {
  organization_busy: "Another change is being saved. Try again in a moment.",
  network_error: "Datadensity office can't reach its server. Check your connection and try again.",
  invalid_request: "Some fields need attention.",
};

/** One place that turns API errors into words, with a way forward where there is one. */
export function ApiErrorAlert({ error }: { error: unknown }) {
  if (!error) return null;
  const code = errorCode(error);
  if (code && code in STORAGE_HELP) {
    return (
      <Alert tone="negative">
        {STORAGE_HELP[code]}{" "}
        <Link href="/integrations" className="text-accent underline underline-offset-4">
          Go to Integrations
        </Link>
      </Alert>
    );
  }
  const message =
    (code && MESSAGES[code]) ||
    (error instanceof Error ? error.message : "Something went wrong.");
  return <Alert tone="negative">{message}</Alert>;
}
