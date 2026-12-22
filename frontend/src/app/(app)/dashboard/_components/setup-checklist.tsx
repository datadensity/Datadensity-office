"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useSession } from "@/components/session/session-provider";
import { Badge } from "@/components/ui/badge";
import { Panel } from "@/components/ui/panel";
import type { FinanceSummary } from "@/lib/api/finance";
import { getGoogleConnection } from "@/lib/api/integrations";
import { cn } from "@/lib/cn";

export function SetupChecklist({ summary }: { summary: FinanceSummary | null }) {
  const { organization } = useSession();
  const [driveConnected, setDriveConnected] = useState<boolean | null>(null);

  useEffect(() => {
    getGoogleConnection()
      .then((c) => setDriveConnected(c.connected))
      .catch(() => setDriveConnected(false));
  }, []);

  const steps = [
    { label: "Sign in with Google", done: true },
    { label: "Create your organisation", done: Boolean(organization) },
    { label: "Connect Google Drive", done: driveConnected === true, href: "/integrations" },
    {
      label: "Create your finance spreadsheet",
      done: Boolean(organization?.spreadsheet_url),
      href: "/integrations",
    },
    {
      label: "Add your first customer",
      done: (summary?.customers ?? 0) > 0,
      href: "/contacts/customers/new",
    },
    {
      label: "Create your first invoice",
      done: (summary?.invoices ?? 0) > 0,
      href: "/invoices/new",
    },
  ];

  // Once everything is set up (and Drive is known to be connected) the checklist steps aside.
  if (driveConnected !== null && steps.every((s) => s.done)) return null;

  return (
    <Panel title="Get started">
      <ol className="-my-3.5 divide-y divide-line">
        {steps.map((s, i) => (
          <li key={s.label} className="flex items-center justify-between gap-4 py-3.5">
            <span className="flex items-center gap-4">
              <span className={cn("w-4 text-[11px]", s.done ? "text-positive" : "text-faint")}>
                {s.done ? "✓" : String(i + 1).padStart(2, "0")}
              </span>
              <span
                className={s.done ? "text-muted line-through decoration-line-strong" : "text-fg"}
              >
                {s.href && !s.done ? (
                  <Link
                    href={s.href}
                    className="underline decoration-accent underline-offset-4 hover:text-accent"
                  >
                    {s.label}
                  </Link>
                ) : (
                  s.label
                )}
              </span>
            </span>
            {s.done ? <Badge tone="positive">Done</Badge> : <Badge tone="accent">To do</Badge>}
          </li>
        ))}
      </ol>
    </Panel>
  );
}
