import { ApiError } from "./client";

export function errorCode(error: unknown): string | null {
  return error instanceof ApiError ? error.body.code : null;
}

interface ValidationIssue {
  loc: (string | number)[];
  msg: string;
}

/**
 * Field messages from a 422 response, keyed by dotted path without "body"
 * (e.g. "email", "lines.0.unit_price").
 */
export function fieldErrors(error: unknown): Record<string, string> {
  if (!(error instanceof ApiError) || error.body.code !== "invalid_request") return {};
  const issues = (error.body.details.errors ?? []) as ValidationIssue[];
  const out: Record<string, string> = {};
  for (const issue of issues) {
    const path = issue.loc.filter((p) => p !== "body").join(".");
    out[path] ??= issue.msg.replace(/^Value error, /, "");
  }
  return out;
}
