"use client";

import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import type { OnboardingLink } from "@/lib/api/hr";
import { formatDateTime } from "@/lib/locale";

/** A fresh onboarding or PIN reset link, to copy and send by hand. Shown only once. */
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
        Send it to {name} yourself, on WhatsApp or by email. It works once and expires on{" "}
        <span className="text-fg">{formatDateTime(link.expires_at)}</span>. It is shown only now;
        if it gets lost, make a new one from the employee&rsquo;s page.
      </p>
    </div>
  );
}
