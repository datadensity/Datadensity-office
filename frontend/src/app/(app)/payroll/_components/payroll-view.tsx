"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Money } from "@/components/finance/money";
import { RunStatusBadge } from "@/components/hr/tds-status";
import { useOrganization } from "@/components/session/session-provider";
import { Button, ButtonLink } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Input } from "@/components/ui/field";
import { Panel } from "@/components/ui/panel";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { hrFieldErrors } from "@/lib/api/hr";
import { monthLabel, monthOf, nextMonth, payrollApi, type PayrollRun } from "@/lib/api/payroll";
import { formatDate } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

export function PayrollView() {
  const org = useOrganization();
  const runs = useResource(() => payrollApi.list(org.id), `payroll:${org.id}`);

  return (
    <div className="flex flex-col gap-6">
      <ApiErrorAlert error={runs.error} />
      {runs.data && <Start runs={runs.data} />}
      {!runs.data ? (
        !runs.error && <p className="text-[13px] text-muted">Loading…</p>
      ) : runs.data.length === 0 ? (
        <EmptyState
          title="No payroll yet."
          description="Start with the first month you want Datadensity office to pay. Everyone onboarded with a salary and a joining date is included; you then enter unpaid leave, bonuses and TDS decisions before approving."
        />
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Month</Th>
              <Th align="right">People</Th>
              <Th align="right">Gross</Th>
              <Th align="right">TDS held</Th>
              <Th align="right">Net pay</Th>
              <Th>Status</Th>
              <Th>TDS deposit</Th>
            </tr>
          </thead>
          <tbody>
            {runs.data.map((r) => (
              <Tr key={r.id}>
                <Td>
                  <Link href={`/payroll/${r.id}`} className="text-fg hover:text-accent">
                    {r.month_label}
                  </Link>
                </Td>
                <Td align="right" className="tabular-nums text-muted">
                  {r.employee_count}
                </Td>
                <Td align="right">
                  <Money amount={r.total_gross} currency={r.currency} />
                </Td>
                <Td align="right">
                  <Money amount={r.total_tds} currency={r.currency} />
                </Td>
                <Td align="right">
                  <Money amount={r.total_net} currency={r.currency} />
                </Td>
                <Td>
                  <RunStatusBadge status={r.status} />
                </Td>
                <Td className="text-[12px] text-muted">
                  <Deposit run={r} />
                </Td>
              </Tr>
            ))}
          </tbody>
        </Table>
      )}
    </div>
  );
}

function Deposit({ run: r }: { run: PayrollRun }) {
  if (r.status === "DRAFT") return <span className="text-faint">—</span>;
  if (Number(r.total_tds) <= 0) return <span className="text-faint">No TDS held</span>;
  if (r.challan_recorded_at && r.challan_date) return <>Deposited {formatDate(r.challan_date)}</>;
  return <span className="text-accent">Due by {formatDate(r.tds_due_date)}</span>;
}

/** Start the next month: the first run may be any month up to this one; then month by month. */
function Start({ runs }: { runs: PayrollRun[] }) {
  const org = useOrganization();
  const router = useRouter();
  const thisMonth = monthOf(new Date());
  const latest = runs[0];
  const [first, setFirst] = useState(thisMonth);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);

  if (latest?.status === "DRAFT") {
    return (
      <Panel>
        <div className="flex flex-wrap items-center justify-between gap-4">
          <p className="text-[13px] text-muted">
            The {latest.month_label} payroll is a draft. Check it and approve it before starting
            the next month.
          </p>
          <ButtonLink href={`/payroll/${latest.id}`}>Open the draft</ButtonLink>
        </div>
      </Panel>
    );
  }

  const next = latest ? nextMonth(latest.month) : first;
  const ready = next <= thisMonth;

  async function start() {
    setPending(true);
    setError(null);
    try {
      const made = await payrollApi.create(org.id, next);
      router.push(`/payroll/${made.run.id}`);
    } catch (err) {
      setError(err);
      setPending(false);
    }
  }

  return (
    <Panel
      title="Run payroll"
      action={
        <Link href="/payroll/register" className="text-[12px] text-accent hover:underline">
          TDS register
        </Link>
      }
    >
      <div className="flex flex-col gap-4">
        <ApiErrorAlert error={error} />
        <div className="flex flex-wrap items-end gap-4">
          {latest ? (
            <p className="text-[13px] text-muted">
              {ready ? (
                <>
                  Next month to run: <span className="text-fg">{monthLabel(next)}</span>.
                </>
              ) : (
                <>
                  {latest.month_label} is done. {monthLabel(next)} can be run once it starts.
                </>
              )}
            </p>
          ) : (
            <Field
              label="First month"
              htmlFor="payroll-first"
              hint="Earlier months of the tax year go in each employee's opening figures."
              error={hrFieldErrors(error).month}
            >
              <Input
                id="payroll-first"
                type="month"
                value={first}
                max={thisMonth}
                onChange={(e) => setFirst(e.target.value)}
                className="w-48"
              />
            </Field>
          )}
          <Button onClick={start} disabled={pending || !ready || !next}>
            {pending ? "Working it out…" : `Start ${monthLabel(next)}`}
          </Button>
        </div>
      </div>
    </Panel>
  );
}
