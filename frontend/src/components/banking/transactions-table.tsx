"use client";

import Link from "next/link";
import { useState } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Money } from "@/components/finance/money";
import { useOrganization } from "@/components/session/session-provider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { bankingApi, TRANSACTION_LABEL, type Transaction } from "@/lib/api/banking";
import { canManage } from "@/lib/api/organizations";
import { formatDate } from "@/lib/locale";
import { cn } from "@/lib/cn";

interface Row {
  transaction: Transaction;
  /** Running balance after this line (passbook view only). */
  balance?: string | null;
}

interface TransactionsTableProps {
  rows: Row[] | null;
  /** Show which account each line belongs to (the all-accounts view). */
  showAccount?: boolean;
  /** Called after a void, so the caller reloads balances. */
  onChanged: () => void;
  empty?: string;
}

/** Money in and out of accounts. A void line stays visible, struck through. */
export function TransactionsTable({ rows, showAccount, onChanged, empty }: TransactionsTableProps) {
  const org = useOrganization();
  const manager = canManage(org.role);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState<string | null>(null);
  const passbook = rows?.some((r) => r.balance !== undefined) ?? false;
  const columns = 4 + (showAccount ? 1 : 0) + (passbook ? 1 : 0) + (manager ? 1 : 0);

  async function voidLine(t: Transaction) {
    const linked = t.invoice_id
      ? " The invoice goes back to unpaid by this amount."
      : t.expense_id
        ? " The expense goes back to unpaid."
        : t.transfer_id
          ? " Both sides of the transfer are voided."
          : "";
    const reason = prompt(`Void this entry?${linked}\n\nReason (optional):`);
    if (reason === null) return;
    setPending(t.id);
    setError(null);
    try {
      await bankingApi.void(org.id, t.id, t.version, reason.trim());
      onChanged();
    } catch (err) {
      setError(err);
    } finally {
      setPending(null);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <ApiErrorAlert error={error} />
      <Table>
        <thead>
          <tr>
            <Th>Date</Th>
            {showAccount && <Th>Account</Th>}
            <Th>Details</Th>
            <Th align="right">Money in</Th>
            <Th align="right">Money out</Th>
            {passbook && <Th align="right">Balance</Th>}
            {manager && <Th align="right">{""}</Th>}
          </tr>
        </thead>
        <tbody>
          {rows?.map(({ transaction: t, balance }) => {
            const isVoid = t.status === "VOID";
            const muted = cn(isVoid && "text-faint line-through");
            return (
              <Tr key={t.id}>
                <Td className={cn("whitespace-nowrap", muted)}>{formatDate(t.transaction_date)}</Td>
                {showAccount && (
                  <Td>
                    <Link
                      href={`/banking/accounts/${t.account_id}`}
                      className="text-muted hover:text-accent hover:underline"
                    >
                      {t.account_name ?? "Account"}
                    </Link>
                  </Td>
                )}
                <Td>
                  <div className="flex flex-col gap-1">
                    <span className="flex flex-wrap items-center gap-2">
                      <span className={cn("text-fg", muted)}>
                        {t.party ?? TRANSACTION_LABEL[t.kind]}
                      </span>
                      {isVoid && <Badge tone="negative">Void</Badge>}
                    </span>
                    <span className="text-[12px] text-faint">
                      {TRANSACTION_LABEL[t.kind]}
                      {t.description && ` · ${t.description}`}
                      {t.reference && ` · Ref ${t.reference}`}
                      {t.invoice_id && (
                        <>
                          {" · "}
                          <Link href={`/invoices/${t.invoice_id}`} className="text-accent hover:underline">
                            Invoice
                          </Link>
                        </>
                      )}
                      {t.expense_id && (
                        <>
                          {" · "}
                          <Link href={`/expenses/${t.expense_id}`} className="text-accent hover:underline">
                            Expense
                          </Link>
                        </>
                      )}
                      {isVoid && t.void_reason && ` · Voided: ${t.void_reason}`}
                    </span>
                  </div>
                </Td>
                <Td align="right" className={cn("text-positive", muted)}>
                  {t.direction === "IN" ? <Money amount={t.amount} currency={t.currency} /> : ""}
                </Td>
                <Td align="right" className={muted}>
                  {t.direction === "OUT" ? <Money amount={t.amount} currency={t.currency} /> : ""}
                </Td>
                {passbook && (
                  <Td align="right" className="text-muted">
                    {balance ? <Money amount={balance} currency={t.currency} /> : "—"}
                  </Td>
                )}
                {manager && (
                  <Td align="right">
                    {!isVoid && (
                      <Button
                        variant="ghost"
                        className="h-7 px-2 text-[12px]"
                        disabled={pending !== null}
                        onClick={() => void voidLine(t)}
                      >
                        {pending === t.id ? "Voiding…" : "Void"}
                      </Button>
                    )}
                  </Td>
                )}
              </Tr>
            );
          })}
          {rows?.length === 0 && (
            <Tr>
              <Td colSpan={columns} className="text-muted">
                {empty ?? "No money in or out yet."}
              </Td>
            </Tr>
          )}
          {!rows && (
            <Tr>
              <Td colSpan={columns} className="text-muted">
                Loading…
              </Td>
            </Tr>
          )}
        </tbody>
      </Table>
    </div>
  );
}
