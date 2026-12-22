"use client";

import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Money } from "@/components/finance/money";
import { useOrganization } from "@/components/session/session-provider";
import { Stat } from "@/components/ui/stat";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { errorCode } from "@/lib/api/errors";
import type { Overview } from "@/lib/api/finance";
import { formatMoney } from "@/lib/money";
import type { Resource } from "@/lib/use-resource";

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** Headline figures in the organisation's currency, plus a breakdown when there are others. */
export function FinanceOverview({ overview }: { overview: Resource<Overview> }) {
  const org = useOrganization();
  const s = overview.data?.summary;
  const waiting = overview.data?.attention;
  const base = s?.currencies.find((c) => c.currency === org.base_currency);
  const money = (amount: string | undefined) =>
    amount === undefined ? "—" : formatMoney(amount, org.base_currency);
  const others = s?.currencies.filter((c) => c.currency !== org.base_currency) ?? [];

  // Before the spreadsheet exists there is nothing to sum; the checklist says what to do.
  const notReady = errorCode(overview.error) === "spreadsheet_missing";

  return (
    <div className="flex flex-col gap-6">
      {!notReady && <ApiErrorAlert error={overview.error} />}
      <div className="grid grid-cols-1 gap-px border border-line bg-line sm:grid-cols-2 lg:grid-cols-4">
        <Stat
          label="Invoiced revenue"
          value={money(base?.invoiced)}
          hint={base ? `${money(base.collected)} collected` : "Approved invoices"}
        />
        <Stat
          label="Outstanding"
          value={money(base?.receivable)}
          hint={
            s && base
              ? `${money(base.overdue)} overdue · ${plural(s.overdue_invoices, "invoice")}`
              : "Approved and sent, unpaid"
          }
        />
        <Stat
          label="Expenses"
          value={money(base?.expenses_this_month)}
          hint={base ? `This month · ${money(base.unpaid_expenses)} unpaid` : "This month"}
        />
        <Stat
          label="Pending approvals"
          value={waiting ? String(waiting.approvals) : "—"}
          hint={
            s
              ? `${plural(s.invoices_awaiting_approval, "invoice")} · ${plural(s.expenses_awaiting_approval, "expense")}`
              : "Invoices and expenses"
          }
        />
      </div>

      {others.length > 0 && (
        <Table>
          <thead>
            <tr>
              <Th>Other currencies</Th>
              <Th align="right">Invoiced</Th>
              <Th align="right">Outstanding</Th>
              <Th align="right">Overdue</Th>
              <Th align="right">Expenses this month</Th>
              <Th align="right">Unpaid bills</Th>
            </tr>
          </thead>
          <tbody>
            {others.map((c) => (
              <Tr key={c.currency}>
                <Td className="text-muted">{c.currency}</Td>
                <Td align="right">
                  <Money amount={c.invoiced} currency={c.currency} />
                </Td>
                <Td align="right">
                  <Money amount={c.receivable} currency={c.currency} />
                </Td>
                <Td align="right">
                  <Money amount={c.overdue} currency={c.currency} />
                </Td>
                <Td align="right">
                  <Money amount={c.expenses_this_month} currency={c.currency} />
                </Td>
                <Td align="right">
                  <Money amount={c.unpaid_expenses} currency={c.currency} />
                </Td>
              </Tr>
            ))}
          </tbody>
        </Table>
      )}
    </div>
  );
}
