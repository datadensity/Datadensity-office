"use client";

import Link from "next/link";
import { Money } from "@/components/finance/money";
import { Panel } from "@/components/ui/panel";
import { KIND_LABEL } from "@/lib/api/banking";
import type { AccountBalance } from "@/lib/api/finance";
import { cn } from "@/lib/cn";

/** Balance of each bank and cash account. Hidden until the first account exists. */
export function BankBalances({ accounts }: { accounts: AccountBalance[] | null | undefined }) {
  if (!accounts?.length) return null;
  return (
    <Panel
      title="Bank & cash"
      action={
        <Link href="/banking" className="text-[11px] text-muted hover:text-accent">
          Open →
        </Link>
      }
    >
      <ul className="flex flex-col divide-y divide-line text-[13px]">
        {accounts.map((a) => (
          <li key={a.id} className="py-2.5 first:pt-0 last:pb-0">
            <Link
              href={`/banking/accounts/${a.id}`}
              className="group flex items-baseline justify-between gap-4"
            >
              <span className="flex min-w-0 flex-col">
                <span className="truncate text-fg group-hover:text-accent">{a.name}</span>
                <span className="text-[11px] text-faint">{KIND_LABEL[a.kind]}</span>
              </span>
              <Money
                amount={a.balance}
                currency={a.currency}
                className={cn(Number(a.balance) < 0 ? "text-negative" : "text-fg")}
              />
            </Link>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
