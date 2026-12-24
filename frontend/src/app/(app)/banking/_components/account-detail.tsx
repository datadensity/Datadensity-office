"use client";

import { notFound } from "next/navigation";
import { useState, type ReactNode } from "react";
import { TransactionsTable } from "@/components/banking/transactions-table";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Money } from "@/components/finance/money";
import { useOrganization } from "@/components/session/session-provider";
import { Badge } from "@/components/ui/badge";
import { BackLink } from "@/components/ui/back-link";
import { Button, ButtonLink } from "@/components/ui/button";
import { Loading } from "@/components/ui/loading";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { bankingApi, KIND_LABEL, type BankAccount } from "@/lib/api/banking";
import { ApiError } from "@/lib/api/client";
import { canManage } from "@/lib/api/organizations";
import { cn } from "@/lib/cn";
import { formatDate } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

export function AccountDetail({ id }: { id: string }) {
  const org = useOrganization();
  const account = useResource(() => bankingApi.account(org.id, id), `${org.id}:${id}`);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);

  if (account.error instanceof ApiError && account.error.status === 404) notFound();
  if (!account.data) {
    return account.error ? <ApiErrorAlert error={account.error} /> : <Loading />;
  }
  const a = account.data;
  const manager = canManage(org.role);
  const archived = a.status === "ARCHIVED";

  async function run(write: () => Promise<BankAccount>) {
    setPending(true);
    setError(null);
    try {
      await write();
      await account.reload();
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  // Newest first, like the all-accounts list; the running balance comes from the API.
  const rows = [...(a.passbook ?? [])]
    .reverse()
    .map((p) => ({ transaction: p.transaction, balance: p.balance_after }));

  return (
    <div className="flex flex-col gap-8">
      <BackLink href="/banking">Banking</BackLink>
      <PageHeader
        eyebrow={`${KIND_LABEL[a.kind]}${archived ? " · Archived" : ""}`}
        title={a.name}
        actions={
          manager && (
            <>
              {!archived && (
                <>
                  <ButtonLink href={`/banking/accounts/${a.id}/edit`} variant="secondary">
                    Edit
                  </ButtonLink>
                  <ButtonLink
                    href={`/banking/entries/new?mode=transfer&account=${a.id}`}
                    variant="secondary"
                  >
                    Transfer
                  </ButtonLink>
                  <ButtonLink href={`/banking/entries/new?account=${a.id}`}>New entry</ButtonLink>
                </>
              )}
            </>
          )
        }
      />

      <ApiErrorAlert error={error} />

      <div className="grid gap-px border border-line bg-line sm:grid-cols-4">
        <Figure label="Balance">
          <Money
            amount={a.balance}
            currency={a.currency}
            className={Number(a.balance) < 0 ? "text-negative" : undefined}
          />
        </Figure>
        <Figure label={`Opening · ${formatDate(a.opening_date)}`}>
          <Money amount={a.opening_balance} currency={a.currency} />
        </Figure>
        <Figure label="Money in">
          <Money amount={a.money_in} currency={a.currency} className="text-positive" />
        </Figure>
        <Figure label="Money out">
          <Money amount={a.money_out} currency={a.currency} />
        </Figure>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <Panel title="Passbook" className="lg:col-span-2">
          <TransactionsTable
            rows={rows}
            onChanged={() => void account.reload()}
            empty="No money in or out yet. Record a payment on an invoice or expense, or add an entry."
          />
        </Panel>

        <div className="flex flex-col gap-6">
          <Panel
            title="Details"
            action={a.is_default ? <Badge tone="accent">Default</Badge> : undefined}
          >
            <dl className="flex flex-col gap-3 text-[13px]">
              <Row label="Bank">{a.bank_name}</Row>
              <Row label="Number">{a.account_number}</Row>
              <Row label="IFSC">{a.ifsc}</Row>
              <Row label="Currency">{a.currency}</Row>
              <Row label="Notes">{a.notes}</Row>
            </dl>
            {manager && (
              <div className="mt-5 flex flex-col gap-3">
                {!archived && !a.is_default && (
                  <Button
                    variant="secondary"
                    disabled={pending}
                    onClick={() =>
                      void run(() => bankingApi.accountAction(org.id, a.id, "default", a.version))
                    }
                  >
                    Make default
                  </Button>
                )}
                <Button
                  variant={archived ? "secondary" : "ghost"}
                  disabled={pending}
                  onClick={() => {
                    if (
                      archived ||
                      confirm(
                        "Archive this account? It's hidden from pickers; its history and balance are kept.",
                      )
                    ) {
                      void run(() =>
                        bankingApi.accountAction(
                          org.id,
                          a.id,
                          archived ? "restore" : "archive",
                          a.version,
                        ),
                      );
                    }
                  }}
                >
                  {archived ? "Restore account" : "Archive account"}
                </Button>
              </div>
            )}
          </Panel>
          <p className="text-[12px] leading-relaxed text-faint">
            The balance is the opening balance plus money in, minus money out. A mistake is voided,
            never deleted, so the history stays complete. Every line is also in the BankTransactions
            tab of your spreadsheet.
          </p>
        </div>
      </div>
    </div>
  );
}

function Figure({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-3 bg-surface p-5">
      <span className="text-[11px] uppercase tracking-[0.18em] text-muted">{label}</span>
      <span className={cn("text-2xl tabular-nums text-fg")}>{children}</span>
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-4">
      <dt className="text-muted">{label}</dt>
      <dd className="text-right text-fg">{children || "—"}</dd>
    </div>
  );
}
