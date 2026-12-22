"use client";

import Link from "next/link";
import type { Attention } from "@/lib/api/finance";
import { cn } from "@/lib/cn";

/** What is waiting for a person, with a way to each queue. */
export function WaitingList({ attention }: { attention: Attention | null }) {
  const rows = [
    { label: "Approval requests", count: attention?.approvals, href: "/approvals" },
    { label: "Messages to review", count: attention?.messages, href: "/inbox" },
    { label: "Documents to review", count: attention?.documents, href: "/documents" },
  ];

  return (
    <ul className="-my-3 divide-y divide-line">
      {rows.map((r) => (
        <li key={r.label}>
          <Link
            href={r.href}
            className="group flex items-center justify-between gap-4 py-3 text-[13px]"
          >
            <span className="text-muted group-hover:text-fg">{r.label}</span>
            <span
              className={cn(
                "tabular-nums",
                r.count ? "text-accent" : "text-faint",
                "group-hover:underline underline-offset-4",
              )}
            >
              {r.count ?? "—"}
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
