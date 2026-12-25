"use client";

import Link from "next/link";
import { useState } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Money } from "@/components/finance/money";
import { TdsStatusBadge } from "@/components/hr/tds-status";
import { useOrganization } from "@/components/session/session-provider";
import { BackLink } from "@/components/ui/back-link";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Select } from "@/components/ui/field";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { monthOf, payrollApi, taxYearOf } from "@/lib/api/payroll";
import { formatDate } from "@/lib/locale";
import { formatMoney } from "@/lib/money";
import { useResource } from "@/lib/use-resource";

const yearLabel = (y: number) => `${y}-${String((y + 1) % 100).padStart(2, "0")}`;

/** Who had TDS held, and who did not, month by month (D-051). */
export function TdsRegisterView() {
  const org = useOrganization();
  const current = taxYearOf(monthOf(new Date()));
  const [year, setYear] = useState(current);
  const reg = useResource(() => payrollApi.register(org.id, year), `tds-register:${org.id}:${year}`);
  const r = reg.data;

  return (
    <div className="flex flex-col gap-8">
      <BackLink href="/payroll">Payroll</BackLink>
      <PageHeader
        eyebrow="Payroll"
        title="TDS register"
        description="For each employee and month: the salary, the TDS worked out, what was actually held, and why when it was not. For your CA's quarterly return."
        actions={
          <Field label="Tax year" htmlFor="reg-year">
            <Select id="reg-year" value={year} onChange={(e) => setYear(Number(e.target.value))}>
              {[current, current - 1, current - 2].map((y) => (
                <option key={y} value={y}>
                  {yearLabel(y)}
                </option>
              ))}
            </Select>
          </Field>
        }
      />
      <ApiErrorAlert error={reg.error} />
      {!r ? (
        !reg.error && <p className="text-[13px] text-muted">Loading…</p>
      ) : r.rows.length === 0 ? (
        <EmptyState
          title={`No approved payroll in ${r.label}.`}
          description="Months appear here once their payroll is approved."
        />
      ) : (
        <>
          <div className="grid grid-cols-1 gap-px border border-line bg-line sm:grid-cols-3">
            <Figure label="Salary paid" value={formatMoney(r.total_gross, r.currency)} />
            <Figure label="TDS held" value={formatMoney(r.total_tds, r.currency)} />
            <Figure label="TDS deposited" value={formatMoney(r.total_deposited, r.currency)} />
          </div>

          <Panel title={`By employee · ${r.label}`}>
            <Table>
              <thead>
                <tr>
                  <Th>Employee</Th>
                  <Th>PAN</Th>
                  <Th align="right">Salary</Th>
                  <Th align="right">TDS held</Th>
                  <Th align="right">Months held</Th>
                  <Th align="right">Not held</Th>
                  <Th align="right">No TDS due</Th>
                </tr>
              </thead>
              <tbody>
                {r.employees.map((e) => (
                  <Tr key={e.employee_id}>
                    <Td>
                      <Link href={`/people/${e.employee_id}`} className="text-fg hover:text-accent">
                        {e.employee_name}
                      </Link>
                      <span className="ml-2 font-mono text-[11px] text-faint">{e.employee_code}</span>
                    </Td>
                    <Td className="font-mono text-[12px] text-muted">{e.pan ?? "—"}</Td>
                    <Td align="right">
                      <Money amount={e.gross} currency={r.currency} />
                    </Td>
                    <Td align="right">
                      <Money amount={e.tds} currency={r.currency} />
                    </Td>
                    <Td align="right" className="tabular-nums">
                      {e.months_held}
                    </Td>
                    <Td
                      align="right"
                      className={e.months_not_held ? "tabular-nums text-negative" : "tabular-nums text-faint"}
                    >
                      {e.months_not_held}
                    </Td>
                    <Td align="right" className="tabular-nums text-muted">
                      {e.months_nil}
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          </Panel>

          <Panel title="Month by month">
            <Table>
              <thead>
                <tr>
                  <Th>Month</Th>
                  <Th>Employee</Th>
                  <Th align="right">Salary</Th>
                  <Th align="right">Worked out</Th>
                  <Th align="right">Held</Th>
                  <Th>TDS</Th>
                  <Th>Challan</Th>
                </tr>
              </thead>
              <tbody>
                {r.rows.map((x) => (
                  <Tr key={x.payslip_id}>
                    <Td className="whitespace-nowrap text-muted">{x.month_label}</Td>
                    <Td>
                      {x.employee_name}
                      <span className="ml-2 font-mono text-[11px] text-faint">{x.employee_code}</span>
                    </Td>
                    <Td align="right">
                      <Money amount={x.gross} currency={r.currency} />
                    </Td>
                    <Td align="right" className="text-muted">
                      <Money amount={x.tds_computed} currency={r.currency} />
                    </Td>
                    <Td align="right">
                      <Money amount={x.tds} currency={r.currency} className="text-fg" />
                    </Td>
                    <Td>
                      <TdsStatusBadge status={x.tds_status} />
                      {x.tds_reason && (
                        <span className="block max-w-56 text-[11px] text-faint">{x.tds_reason}</span>
                      )}
                    </Td>
                    <Td className="whitespace-nowrap font-mono text-[11px] text-muted">
                      {x.challan_serial
                        ? `${x.challan_bsr_code}/${x.challan_serial} · ${x.challan_date ? formatDate(x.challan_date) : ""}`
                        : Number(x.tds) > 0
                          ? "not deposited"
                          : "—"}
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          </Panel>
        </>
      )}
    </div>
  );
}

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-col gap-2 bg-surface p-5">
      <span className="text-[11px] uppercase tracking-[0.18em] text-muted">{label}</span>
      <span className="text-2xl tabular-nums text-fg">{value}</span>
    </div>
  );
}
