"use client";

import Link from "next/link";
import { useState } from "react";
import { TransactionsTable } from "@/components/banking/transactions-table";
import { useAccounts } from "@/components/banking/use-accounts";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Money } from "@/components/finance/money";
import { useOrganization } from "@/components/session/session-provider";
import { Badge } from "@/components/ui/badge";
import { ButtonLink } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Select } from "@/components/ui/field";
import { Panel } from "@/components/ui/panel";
import { bankingApi, KIND_LABEL, type BankAccount } from "@/lib/api/banking";
import { canManage } from "@/lib/api/organizations";
import { cn } from "@/lib/cn";
import { formatMoney } from "@/lib/money";
import { useResource } from "@/lib/use-resource";

export function BankingView() {
  const org = useOrganization();
  const manager = canManage(org.role);
  const accounts = useAccounts();
  const [filter, setFilter] = useState("");
  const transactions = useResource(
    () => bankingApi.transactions(org.id, filter || undefined),
    `transactions:${org.id}:${filter}`,
  );

  function reload() {
    void accounts.reload();
    void transactions.reload();
  }

  if (accounts.data?.length === 0) {
    return (
      <div className="flex flex-col gap-6">
        <ApiErrorAlert error={accounts.error} />
        <EmptyState
          title="No accounts yet"
          description="Add your bank accounts (e.g. HDFC Current) and a Cash account. Then every payment you record lands in an account, and Datadensity office keeps each balance up to date, like a passbook."
          action={
            manager && (
              <ButtonLink href="/banking/accounts/new" variant="secondary">
                Add account
              </ButtonLink>
            )
          }
        />
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-wrap items-center justify-end gap-3">
        {manager && (
          <>
            <ButtonLink href="/banking/accounts/new" variant="secondary">
              Add account
            </ButtonLink>
            <ButtonLink href="/banking/entries/new?mode=transfer" variant="secondary">
              Transfer
            </ButtonLink>
            <ButtonLink href="/banking/entries/new">New entry</ButtonLink>
          </>
        )}
      </div>

      <ApiErrorAlert error={accounts.error} />

      <AccountGrid accounts={accounts.data} />

      <Panel
        title="Money in and out"
        action={
          <Select
            aria-label="Account"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            className="h-8 w-56 text-[12px]"
          >
            <option value="">All accounts</option>
            {accounts.data?.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
          </Select>
        }
      >
        <ApiErrorAlert error={transactions.error} />
        <TransactionsTable
          rows={transactions.data?.map((t) => ({ transaction: t })) ?? null}
          showAccount={!filter}
          onChanged={reload}
        />
      </Panel>
    </div>
  );
}

function AccountGrid({ accounts }: { accounts: BankAccount[] | null }) {
  if (!accounts) return <p className="text-[13px] text-muted">Loading…</p>;
  const totals = new Map<string, number>();
  for (const a of accounts) totals.set(a.currency, (totals.get(a.currency) ?? 0) + Number(a.balance));
  return (
    <div className="flex flex-col gap-3">
      <div className="grid gap-px border border-line bg-line sm:grid-cols-2 xl:grid-cols-4">
        {accounts.map((a) => (
          <Link
            key={a.id}
            href={`/banking/accounts/${a.id}`}
            className="group flex flex-col gap-3 bg-surface p-5 transition-colors hover:bg-raised"
          >
            <span className="flex items-center justify-between gap-2">
              <span className="text-[11px] uppercase tracking-[0.18em] text-muted">
                {KIND_LABEL[a.kind]}
              </span>
              {a.is_default && <Badge tone="accent">Default</Badge>}
            </span>
            <span className="truncate text-[15px] text-fg group-hover:text-accent">{a.name}</span>
            <Money
              amount={a.balance}
              currency={a.currency}
              className={cn("text-2xl", Number(a.balance) < 0 ? "text-negative" : "text-fg")}
            />
            <span className="truncate text-[12px] text-faint">
              {[a.bank_name, a.account_number && `••${a.account_number.slice(-4)}`]
                .filter(Boolean)
                .join(" · ") || " "}
            </span>
          </Link>
        ))}
      </div>
      {accounts.length > 1 && (
        <p className="text-right text-[12px] text-muted">
          Total{" "}
          {[...totals.entries()]
            .map(([c, v]) => formatMoney(v.toFixed(2), c))
            .join(" · ")}
        </p>
      )}
    </div>
  );
}
