"use client";

import Link from "next/link";
import { useState } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Money } from "@/components/finance/money";
import { useOrganization } from "@/components/session/session-provider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { bankingApi, type Transaction } from "@/lib/api/banking";
import { canManage } from "@/lib/api/organizations";
import { cn } from "@/lib/cn";
import { formatDate } from "@/lib/locale";

interface PaymentLinesProps {
  lines: Transaction[];
  /** What a void undoes, in words, for the confirmation. */
  voidEffect: string;
  onChanged: () => void;
}

/** Payments of one invoice or expense, with the account each went through. */
export function PaymentLines({ lines, voidEffect, onChanged }: PaymentLinesProps) {
  const org = useOrganization();
  const manager = canManage(org.role);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);

  async function voidLine(t: Transaction) {
    const reason = prompt(`Void this payment? ${voidEffect}\n\nReason (optional):`);
    if (reason === null) return;
    setPending(true);
    setError(null);
    try {
      await bankingApi.void(org.id, t.id, t.version, reason.trim());
      onChanged();
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <ApiErrorAlert error={error} />
      <ul className="flex flex-col divide-y divide-line text-[13px]">
        {lines.map((t) => {
          const isVoid = t.status === "VOID";
          return (
            <li key={t.id} className="flex items-start justify-between gap-3 py-3 first:pt-0 last:pb-0">
              <div className="flex min-w-0 flex-col gap-1">
                <span className={cn("flex items-center gap-2", isVoid && "text-faint line-through")}>
                  <Money amount={t.amount} currency={t.currency} />
                  {isVoid && <Badge tone="negative">Void</Badge>}
                </span>
                <span className="text-[12px] text-faint">
                  {formatDate(t.transaction_date)} ·{" "}
                  <Link
                    href={`/banking/accounts/${t.account_id}`}
                    className="text-muted hover:text-accent hover:underline"
                  >
                    {t.account_name ?? "Account"}
                  </Link>
                  {t.reference && ` · Ref ${t.reference}`}
                </span>
              </div>
              {manager && !isVoid && (
                <Button
                  variant="ghost"
                  className="h-7 px-2 text-[12px]"
                  disabled={pending}
                  onClick={() => void voidLine(t)}
                >
                  Void
                </Button>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
