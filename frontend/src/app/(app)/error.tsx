"use client";

import { Button, ButtonLink } from "@/components/ui/button";

/** A screen failed to render. The sidebar stays; the user can retry or go home. */
export default function ScreenError({ error, retry }: { error: unknown; retry: () => void }) {
  // Server errors carry only a digest (the message stays on the server, in its logs).
  const digest =
    error instanceof Error && "digest" in error
      ? String((error as { digest?: string }).digest)
      : null;
  return (
    <div className="flex flex-col items-start gap-6 border border-line bg-surface p-8">
      <span className="text-[11px] uppercase tracking-[0.2em] text-negative">
        Something went wrong
      </span>
      <h1 className="text-2xl">This screen could not be shown.</h1>
      <p className="max-w-lg text-[13px] text-muted">
        Nothing you saved is lost. Try again; if it keeps happening, the reference below helps us
        find the cause.
      </p>
      <div className="flex gap-3">
        <Button onClick={() => retry()}>Try again</Button>
        <ButtonLink href="/dashboard" variant="secondary">
          Back to overview
        </ButtonLink>
      </div>
      {digest && <p className="font-mono text-[11px] text-faint">Reference: {digest}</p>}
    </div>
  );
}
