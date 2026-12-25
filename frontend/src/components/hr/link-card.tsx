"use client";

import { useRef, useState } from "react";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import type { OnboardingLink } from "@/lib/api/hr";
import { formatDateTime } from "@/lib/locale";

/** A fresh onboarding or PIN reset link. An onboarding link is also emailed to the
 * employee (D-053); the card says whether that worked. Shown only once. */
export function LinkCard({
  link,
  name,
  title = "Onboarding link",
}: {
  link: OnboardingLink;
  name: string;
  title?: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(link.url);
    } catch {
      // No clipboard permission: select it so Ctrl+C works.
      input.current?.select();
      return;
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  return (
    <div className="flex flex-col gap-4 border border-accent/60 bg-ink p-5">
      <span className="text-[11px] uppercase tracking-[0.18em] text-accent">{title}</span>
      {link.emailed_to && (
        <Alert tone="positive">
          Emailed to {link.emailed_to}. You can also copy the link below and send it yourself.
        </Alert>
      )}
      {link.email_error && (
        <Alert tone="negative">
          The email wasn&rsquo;t sent: {link.email_error} Copy the link below and send it to{" "}
          {name} yourself.
        </Alert>
      )}
      <div className="flex flex-col gap-3 sm:flex-row">
        <Input
          ref={input}
          readOnly
          value={link.url}
          aria-label={title}
          onFocus={(e) => e.currentTarget.select()}
          className="font-mono text-[12px]"
        />
        <Button onClick={() => void copy()} className="shrink-0">
          {copied ? "Copied" : "Copy link"}
        </Button>
      </div>
      <p className="text-[13px] leading-relaxed text-muted">
        {link.emailed_to ? "" : `Send it to ${name} yourself, on WhatsApp or by email. `}It works
        once and expires on{" "}
        <span className="text-fg">{formatDateTime(link.expires_at)}</span>. It is shown only now;
        if it gets lost, make a new one from the employee&rsquo;s page.
      </p>
    </div>
  );
}
