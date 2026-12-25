import { Alert } from "@/components/ui/alert";
import { ApiError } from "@/lib/api/client";
import { errorCode } from "@/lib/api/errors";

/** Plain words for what went wrong in the portal; `labels` names form fields. */
export function PortalProblem({
  error,
  issues = {},
  labels = {},
}: {
  error: unknown;
  issues?: Record<string, string>;
  labels?: Record<string, string>;
}) {
  if (!error) return null;
  const code = errorCode(error);
  const list = Object.entries(issues);
  if ((code === "validation_failed" || code === "invalid_request") && list.length > 0) {
    return (
      <Alert tone="negative">
        <span className="text-fg">Please fix {list.length === 1 ? "this" : "these"}:</span>
        <ul className="mt-2 flex list-disc flex-col gap-1 pl-5">
          {list.map(([key, text]) => (
            <li key={key}>{key === "form" ? text : `${labels[key] ?? key}: ${text}`}</li>
          ))}
        </ul>
      </Alert>
    );
  }
  let message = error instanceof Error ? error.message : "Something went wrong.";
  if (error instanceof ApiError && error.status === 429) {
    message = "Too many tries. Wait a minute and try again.";
  } else if (code === "network_error") {
    message = "Can’t reach the server. Check your connection and try again.";
  }
  return <Alert tone="negative">{message}</Alert>;
}
