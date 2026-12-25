"use client";

import Link from "next/link";
import { Money } from "@/components/finance/money";
import type { ActivityItem, ActivityKind } from "@/lib/api/finance";
import { formatDateTime, formatRelative } from "@/lib/locale";

const KIND: Record<ActivityKind, { label: string; href: (id: string) => string }> = {
  invoice: { label: "Invoice", href: (id) => `/invoices/${id}` },
  expense: { label: "Expense", href: (id) => `/expenses/${id}` },
  approval: { label: "Approval", href: (id) => `/approvals/${id}` },
  document: { label: "Document", href: (id) => `/documents/${id}` },
  message: { label: "Message", href: (id) => `/inbox/${id}` },
};

/** The latest changes across records, approvals, documents and messages. */
export function ActivityFeed({ items }: { items: ActivityItem[] | null }) {
  if (!items) return <p className="text-[13px] text-muted">Loading…</p>;
  if (items.length === 0) {
    return (
      <p className="text-[13px] leading-relaxed text-muted">
        Nothing yet. Records you create, documents you upload, messages Datadensity office receives and
        every approval decision will appear here.
      </p>
    );
  }

  return (
    <ol className="-my-3 divide-y divide-line">
      {items.map((item, i) => {
        const kind = KIND[item.kind];
        return (
          <li key={`${item.kind}:${item.id}:${i}`} className="flex items-start gap-4 py-3">
            <span className="mt-0.5 w-20 shrink-0 text-[10px] uppercase tracking-[0.16em] text-faint">
              {kind.label}
            </span>
            <div className="flex min-w-0 flex-1 flex-col gap-1">
              <Link
                href={kind.href(item.id)}
                className="truncate text-[13px] text-fg underline-offset-4 hover:text-accent hover:underline"
              >
                {item.title}
              </Link>
              <span className="text-[12px] text-muted">
                {item.detail}
                <span className="text-faint" title={formatDateTime(item.at)}>
                  {" · "}
                  {formatRelative(item.at)}
                </span>
              </span>
            </div>
            {item.amount && item.currency && (
              <Money
                amount={item.amount}
                currency={item.currency}
                className="shrink-0 text-[13px] text-muted"
              />
            )}
          </li>
        );
      })}
    </ol>
  );
}
