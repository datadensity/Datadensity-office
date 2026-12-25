"use client";

import Link from "next/link";
import { notFound, useRouter } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";
import { AccountSelect } from "@/components/banking/account-select";
import { defaultAccountId, useAccounts } from "@/components/banking/use-accounts";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Money } from "@/components/finance/money";
import { RunStatusBadge, TdsStatusBadge } from "@/components/hr/tds-status";
import { useOrganization } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { BackLink } from "@/components/ui/back-link";
import { Button } from "@/components/ui/button";
import { Field, Input, Textarea } from "@/components/ui/field";
import { Loading } from "@/components/ui/loading";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { Segmented } from "@/components/ui/segmented";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { ApiError } from "@/lib/api/client";
import { hrFieldErrors } from "@/lib/api/hr";
import {
  payrollApi,
  type PayAddition,
  type Payslip,
  type RunDetail as Detail,
  type TdsMode,
} from "@/lib/api/payroll";
import { formatDate, formatDateTime } from "@/lib/locale";
import { formatMoney, todayIso } from "@/lib/money";
import { useResource } from "@/lib/use-resource";

export function RunDetail({ id }: { id: string }) {
  const org = useOrganization();
  const detail = useResource(() => payrollApi.get(org.id, id), `payroll:${org.id}:${id}`);
  const [editing, setEditing] = useState<string | null>(null);

  if (detail.error instanceof ApiError && detail.error.status === 404) notFound();
  if (!detail.data) return detail.error ? <ApiErrorAlert error={detail.error} /> : <Loading />;
  const d = detail.data;
  const r = d.run;
  const draft = r.status === "DRAFT";
  const selected = d.payslips.find((s) => s.id === editing) ?? null;
  const notHeld = d.payslips.filter((s) => s.tds_status === "NOT_HELD").length;

  return (
    <div className="flex flex-col gap-8">
      <BackLink href="/payroll">Payroll</BackLink>
      <PageHeader
        eyebrow={`Payroll · tax year ${r.tax_year}-${String((r.tax_year + 1) % 100).padStart(2, "0")}`}
        title={r.month_label}
        description={
          draft
            ? "Check each payslip, enter unpaid leave and one-off additions, decide TDS, then approve."
            : `Approved by ${r.approved_by ?? "—"}${r.approved_at ? ` on ${formatDateTime(r.approved_at)}` : ""}.`
        }
        actions={<RunStatusBadge status={r.status} />}
      />

      <div className="grid grid-cols-2 gap-px border border-line bg-line lg:grid-cols-4">
        <Figure label="People" value={String(r.employee_count)} />
        <Figure label="Gross pay" value={formatMoney(r.total_gross, r.currency)} />
        <Figure
          label="TDS held"
          value={formatMoney(r.total_tds, r.currency)}
          hint={notHeld ? `${notHeld} not held this month` : undefined}
        />
        <Figure label="Net pay" value={formatMoney(r.total_net, r.currency)} />
      </div>

      {draft && d.skipped.length > 0 && (
        <Alert>
          Not in this payroll:{" "}
          {d.skipped.map((k, i) => (
            <span key={k.employee_id}>
              {i > 0 && "; "}
              <Link href={`/people/${k.employee_id}`} className="text-fg hover:text-accent">
                {k.name}
              </Link>{" "}
              <span className="text-faint">({k.reason.toLowerCase()})</span>
            </span>
          ))}
          .
        </Alert>
      )}

      <div className="grid items-start gap-6 lg:grid-cols-3">
        <div className="flex flex-col gap-6 lg:col-span-2">
          <Payslips
            detail={d}
            editing={editing}
            onEdit={(sid) => setEditing(sid === editing ? null : sid)}
          />
          {draft && selected && (
            <EditPayslip
              key={`${selected.id}:${selected.version}`}
              detail={d}
              slip={selected}
              onSaved={(next) => {
                detail.set(next);
                setEditing(null);
              }}
              onClose={() => setEditing(null)}
            />
          )}
        </div>
        <div className="flex flex-col gap-6">
          {draft && <DraftActions detail={d} onChanged={detail.set} />}
          {r.status === "APPROVED" && <Pay detail={d} onChanged={detail.set} />}
          {r.status !== "DRAFT" && <Books detail={d} />}
          {r.status !== "DRAFT" && <Challan detail={d} onChanged={detail.set} />}
          <Panel title="How TDS is worked out">
            <p className="text-[12px] leading-relaxed text-muted">
              New tax regime. Each month Datadensity office projects the year&rsquo;s salary, works out the
              tax (standard deduction ₹75,000, rebate up to ₹12 lakh, surcharge and 4% cess), takes
              off what was already held, and spreads the rest over the months left. A month without
              TDS is caught up later. Prepared for your CA to check.
            </p>
          </Panel>
        </div>
      </div>
    </div>
  );
}

function Figure({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="flex flex-col gap-2 bg-surface p-5">
      <span className="text-[11px] uppercase tracking-[0.18em] text-muted">{label}</span>
      <span className="text-2xl tabular-nums text-fg">{value}</span>
      {hint && <span className="text-[12px] text-negative">{hint}</span>}
    </div>
  );
}

function Payslips({
  detail: d,
  editing,
  onEdit,
}: {
  detail: Detail;
  editing: string | null;
  onEdit: (id: string) => void;
}) {
  const org = useOrganization();
  const c = d.run.currency;
  const draft = d.run.status === "DRAFT";
  const paid = d.run.status === "PAID";
  return (
    <Table>
      <thead>
        <tr>
          <Th>Employee</Th>
          <Th align="right">Paid days</Th>
          <Th align="right">Gross</Th>
          <Th align="right">TDS</Th>
          <Th>TDS this month</Th>
          <Th align="right">Net</Th>
          <Th />
        </tr>
      </thead>
      <tbody>
        {d.payslips.map((s) => (
          <Tr key={s.id} className={s.id === editing ? "bg-raised" : undefined}>
            <Td>
              <Link href={`/people/${s.employee_id}`} className="text-fg hover:text-accent">
                {s.employee_name}
              </Link>
              <span className="ml-2 font-mono text-[11px] text-faint">{s.employee_code}</span>
              {s.additions.length > 0 && (
                <span className="block text-[11px] text-faint">
                  + {s.additions.map((a) => a.label).join(", ")}
                </span>
              )}
            </Td>
            <Td align="right" className="tabular-nums text-muted">
              {Number(s.paid_days)}/{s.days_in_month}
            </Td>
            <Td align="right">
              <Money amount={s.gross} currency={c} />
            </Td>
            <Td align="right">
              <Money amount={s.tds} currency={c} />
              {s.tds !== s.tds_computed && (
                <span className="block text-[11px] text-faint">
                  worked out {formatMoney(s.tds_computed, c)}
                </span>
              )}
            </Td>
            <Td>
              <TdsStatusBadge status={s.tds_status} />
              {s.tds_reason && (
                <span className="block max-w-48 truncate text-[11px] text-faint" title={s.tds_reason}>
                  {s.tds_reason}
                </span>
              )}
            </Td>
            <Td align="right">
              <Money amount={s.net} currency={c} className="text-fg" />
            </Td>
            <Td align="right" className="whitespace-nowrap text-[12px]">
              {draft ? (
                <button type="button" onClick={() => onEdit(s.id)} className="text-accent hover:underline">
                  {s.id === editing ? "Close" : "Edit"}
                </button>
              ) : (
                <span className="flex flex-col items-end gap-1">
                  <a href={payrollApi.payslipUrl(org.id, s.id)} className="text-accent hover:underline">
                    Payslip
                  </a>
                  {paid && <EmailState slip={s} />}
                </span>
              )}
            </Td>
          </Tr>
        ))}
      </tbody>
    </Table>
  );
}

function EmailState({ slip }: { slip: Payslip }) {
  const org = useOrganization();
  const [state, setState] = useState(slip.email_status);
  const [error, setError] = useState<string | null>(slip.email_error);
  if (state === "SENT") return <span className="text-[11px] text-faint">emailed</span>;
  if (state === "FAILED")
    return (
      <span className="text-[11px] text-negative" title={error ?? undefined}>
        not sent ·{" "}
        <button
          type="button"
          className="text-accent hover:underline"
          onClick={async () => {
            try {
              const s = await payrollApi.resend(org.id, slip.id);
              setState(s.email_status);
              setError(null);
            } catch (err) {
              setError(err instanceof Error ? err.message : String(err));
            }
          }}
        >
          resend
        </button>
      </span>
    );
  return <span className="text-[11px] text-faint">sending…</span>;
}

const TDS_MODES: readonly { value: TdsMode; label: string }[] = [
  { value: "AUTO", label: "Hold as worked out" },
  { value: "CUSTOM", label: "Hold another amount" },
  { value: "SKIP", label: "Don't hold" },
];

function EditPayslip({
  detail: d,
  slip: s,
  onSaved,
  onClose,
}: {
  detail: Detail;
  slip: Payslip;
  onSaved: (d: Detail) => void;
  onClose: () => void;
}) {
  const org = useOrganization();
  const c = d.run.currency;
  const [unpaid, setUnpaid] = useState(String(Number(s.unpaid_days)));
  const [additions, setAdditions] = useState<PayAddition[]>(s.additions);
  const [mode, setMode] = useState<TdsMode>(s.tds_mode);
  const [amount, setAmount] = useState(s.tds_mode === "CUSTOM" ? s.tds : s.tds_computed);
  const [reason, setReason] = useState(s.tds_reason ?? "");
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const errors = hrFieldErrors(error);

  async function save(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      onSaved(
        await payrollApi.editPayslip(org.id, d.run.id, s.id, {
          version: s.version,
          unpaid_days: unpaid || "0",
          additions: additions.filter((a) => a.label.trim() && a.amount),
          tds_mode: mode,
          tds_amount: mode === "CUSTOM" ? amount : undefined,
          tds_reason: mode === "AUTO" ? undefined : reason.trim(),
        }),
      );
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  return (
    <Panel
      title={`${s.employee_name} · ${s.employee_code}`}
      action={
        <button type="button" onClick={onClose} className="text-[12px] text-muted hover:text-fg">
          Close
        </button>
      }
    >
      <form onSubmit={save} className="flex flex-col gap-6">
        <ApiErrorAlert error={error} />
        <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-[13px] sm:grid-cols-4">
          <Fact label="Monthly gross">{formatMoney(s.monthly_gross, c)}</Fact>
          <Fact label="On the rolls">{`${s.employed_days} of ${s.days_in_month} days`}</Fact>
          <Fact label="Basic · HRA · Special">
            {`${formatMoney(s.basic, c)} · ${formatMoney(s.hra, c)} · ${formatMoney(s.special, c)}`}
          </Fact>
          <Fact label="Year so far">{`${formatMoney(s.ytd_gross, c)} paid · ${formatMoney(s.ytd_tds, c)} TDS`}</Fact>
          <Fact label="Projected year">{formatMoney(s.projected_annual_gross, c)}</Fact>
          <Fact label="Tax for the year">{formatMoney(s.projected_annual_tax, c)}</Fact>
          <Fact label="Months left">{String(s.months_left)}</Fact>
          <Fact label="Worked-out TDS">{formatMoney(s.tds_computed, c)}</Fact>
        </dl>

        <Field
          label="Unpaid leave"
          htmlFor="ps-unpaid"
          hint="Days, whole or half"
          error={errors.unpaid_days}
        >
          <Input
            id="ps-unpaid"
            type="number"
            min={0}
            max={s.employed_days}
            step="0.5"
            value={unpaid}
            onChange={(e) => setUnpaid(e.target.value)}
            className="w-32"
          />
        </Field>

        <div className="flex flex-col gap-3">
          <span className="text-[11px] uppercase tracking-[0.16em] text-muted">
            One-off additions
          </span>
          {additions.map((a, i) => (
            <div key={i} className="flex flex-wrap items-center gap-3">
              <Input
                aria-label="What it is for"
                placeholder="Bonus, arrears, incentive…"
                value={a.label}
                maxLength={100}
                onChange={(e) =>
                  setAdditions(additions.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)))
                }
                className="min-w-0 flex-1"
              />
              <Input
                aria-label="Amount"
                type="number"
                min={1}
                step="0.01"
                value={a.amount}
                onChange={(e) =>
                  setAdditions(additions.map((x, j) => (j === i ? { ...x, amount: e.target.value } : x)))
                }
                className="w-36"
              />
              <button
                type="button"
                className="text-[12px] text-muted hover:text-negative"
                onClick={() => setAdditions(additions.filter((_, j) => j !== i))}
              >
                Remove
              </button>
            </div>
          ))}
          {additions.length < 10 && (
            <button
              type="button"
              className="self-start text-[12px] text-accent hover:underline"
              onClick={() => setAdditions([...additions, { label: "", amount: "" }])}
            >
              + Add an amount
            </button>
          )}
        </div>

        <div className="flex flex-col gap-3">
          <Segmented label="TDS this month" options={TDS_MODES} value={mode} onChange={setMode} />
          {mode === "CUSTOM" && (
            <Field label="Amount to hold" htmlFor="ps-tds" error={errors.tds_amount}>
              <Input
                id="ps-tds"
                type="number"
                min={0}
                step="1"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
                className="w-40"
              />
            </Field>
          )}
          {mode !== "AUTO" && (
            <Field
              label="Why"
              htmlFor="ps-reason"
              hint="Recorded on the payslip and in the TDS register"
              error={errors.tds_reason}
            >
              <Textarea
                id="ps-reason"
                rows={2}
                maxLength={500}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </Field>
          )}
          {mode === "SKIP" && Number(s.tds_computed) > 0 && (
            <p className="text-[12px] text-faint">
              The {formatMoney(s.tds_computed, c)} not held this month is spread over the months
              left.
            </p>
          )}
        </div>

        <div className="flex gap-3">
          <Button type="submit" disabled={pending}>
            {pending ? "Saving…" : "Save payslip"}
          </Button>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
        </div>
      </form>
    </Panel>
  );
}

function DraftActions({ detail: d, onChanged }: { detail: Detail; onChanged: (d: Detail) => void }) {
  const org = useOrganization();
  const router = useRouter();
  const [note, setNote] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);
  const r = d.run;

  async function run(what: string, write: () => Promise<void>) {
    setPending(what);
    setError(null);
    try {
      await write();
    } catch (err) {
      setError(err);
    } finally {
      setPending(null);
    }
  }

  return (
    <Panel title="Approve">
      <div className="flex flex-col gap-4">
        <ApiErrorAlert error={error} />
        <p className="text-[12px] leading-relaxed text-muted">
          Approving fixes every payslip and adds two approved expenses: net pay owed to staff, and
          the TDS owed to the government by {formatDate(r.tds_due_date)}.
        </p>
        <Field label="Note" htmlFor="run-note" hint="Optional">
          <Textarea
            id="run-note"
            rows={2}
            maxLength={2000}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </Field>
        <Button
          disabled={pending !== null}
          onClick={() =>
            run("approve", async () =>
              onChanged(
                await payrollApi.approve(org.id, r.id, {
                  version: r.version,
                  note: note.trim() || undefined,
                }),
              ),
            )
          }
        >
          {pending === "approve" ? "Approving…" : `Approve ${r.month_label}`}
        </Button>
        <Button
          variant="ghost"
          disabled={pending !== null}
          onClick={() =>
            run("refresh", async () => onChanged(await payrollApi.refresh(org.id, r.id, r.version)))
          }
        >
          {pending === "refresh" ? "Recalculating…" : "Recalculate"}
        </Button>
        <p className="text-[12px] text-faint">
          Recalculate after changing a salary, joining date or exit. What you entered here is kept.
        </p>
        {deleting ? (
          <div className="flex gap-3">
            <Button
              variant="danger"
              disabled={pending !== null}
              onClick={() =>
                run("delete", async () => {
                  await payrollApi.remove(org.id, r.id, r.version);
                  router.push("/payroll");
                })
              }
            >
              Delete draft
            </Button>
            <Button variant="ghost" onClick={() => setDeleting(false)}>
              Keep
            </Button>
          </div>
        ) : (
          <button
            type="button"
            className="self-start text-[12px] text-muted hover:text-negative"
            onClick={() => setDeleting(true)}
          >
            Delete this draft…
          </button>
        )}
      </div>
    </Panel>
  );
}

function Pay({ detail: d, onChanged }: { detail: Detail; onChanged: (d: Detail) => void }) {
  const org = useOrganization();
  const accounts = useAccounts();
  const r = d.run;
  const [account, setAccount] = useState("");
  const [date, setDate] = useState(todayIso());
  const [reference, setReference] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const banking = (accounts.data?.length ?? 0) > 0;
  const chosen = account || defaultAccountId(accounts.data, r.currency);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      onChanged(
        await payrollApi.pay(org.id, r.id, {
          version: r.version,
          account_id: banking ? chosen : undefined,
          payment_date: date,
          reference: reference.trim() || undefined,
        }),
      );
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  return (
    <Panel title="Pay salaries">
      <form onSubmit={submit} className="flex flex-col gap-4">
        <ApiErrorAlert error={error} />
        <p className="text-[13px] text-muted">
          Transfer each employee&rsquo;s net pay (
          <Money amount={r.total_net} currency={r.currency} className="text-fg" /> in all), then
          record it here. Each employee gets their payslip by email.
        </p>
        {banking && (
          <AccountSelect
            id="payroll-paid-from"
            label="Paid from"
            accounts={accounts.data}
            value={chosen}
            onChange={setAccount}
            currency={r.currency}
          />
        )}
        <div className="grid grid-cols-2 gap-3">
          <Field label="Date" htmlFor="payroll-date">
            <Input
              id="payroll-date"
              type="date"
              value={date}
              max={todayIso()}
              onChange={(e) => setDate(e.target.value)}
            />
          </Field>
          <Field label="Reference" htmlFor="payroll-ref" hint="Batch or UTR">
            <Input
              id="payroll-ref"
              value={reference}
              maxLength={50}
              onChange={(e) => setReference(e.target.value)}
            />
          </Field>
        </div>
        <Button type="submit" disabled={pending}>
          {pending ? "Saving…" : "Mark salaries paid"}
        </Button>
      </form>
    </Panel>
  );
}

function Books({ detail: d }: { detail: Detail }) {
  const r = d.run;
  return (
    <Panel title="In the books">
      <dl className="flex flex-col gap-3 text-[13px]">
        {r.salary_expense_id && (
          <Row label="Net pay">
            <Link href={`/expenses/${r.salary_expense_id}`} className="text-accent hover:underline">
              Expense
            </Link>
            <span className="text-faint"> · {d.salary_paid ? "paid" : "to pay"}</span>
          </Row>
        )}
        {r.tds_expense_id && (
          <Row label="TDS">
            <Link href={`/expenses/${r.tds_expense_id}`} className="text-accent hover:underline">
              Expense
            </Link>
            <span className="text-faint"> · {d.tds_paid ? "deposited" : "to deposit"}</span>
          </Row>
        )}
        {r.paid_at && <Row label="Paid">{formatDateTime(r.paid_at)}</Row>}
        {r.note && <Row label="Note">{r.note}</Row>}
      </dl>
    </Panel>
  );
}

function Challan({ detail: d, onChanged }: { detail: Detail; onChanged: (d: Detail) => void }) {
  const org = useOrganization();
  const accounts = useAccounts();
  const r = d.run;
  const [bsr, setBsr] = useState("");
  const [serial, setSerial] = useState("");
  const [date, setDate] = useState(todayIso());
  const [amount, setAmount] = useState(r.total_tds);
  const [account, setAccount] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const errors = hrFieldErrors(error);
  const banking = (accounts.data?.length ?? 0) > 0;
  const chosen = account || defaultAccountId(accounts.data, r.currency);

  if (Number(r.total_tds) <= 0)
    return (
      <Panel title="TDS deposit">
        <p className="text-[13px] text-muted">No TDS was held this month: nothing to deposit.</p>
      </Panel>
    );
  if (r.challan_recorded_at)
    return (
      <Panel title="TDS deposit">
        <dl className="flex flex-col gap-3 text-[13px]">
          <Row label="BSR code">{r.challan_bsr_code}</Row>
          <Row label="Challan no.">{r.challan_serial}</Row>
          <Row label="Deposited">{r.challan_date && formatDate(r.challan_date)}</Row>
          <Row label="Amount">
            {r.challan_amount && <Money amount={r.challan_amount} currency={r.currency} />}
          </Row>
        </dl>
      </Panel>
    );

  async function submit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      onChanged(
        await payrollApi.challan(org.id, r.id, {
          version: r.version,
          bsr_code: bsr.trim(),
          challan_serial: serial.trim(),
          deposit_date: date,
          amount,
          account_id: banking ? chosen : undefined,
        }),
      );
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  return (
    <Panel title="TDS deposit">
      <form onSubmit={submit} className="flex flex-col gap-4">
        <ApiErrorAlert error={error} />
        <p className="text-[13px] text-muted">
          Deposit <Money amount={r.total_tds} currency={r.currency} className="text-fg" /> by{" "}
          <span className="text-fg">{formatDate(r.tds_due_date)}</span>, then enter the challan
          details from the counterfoil.
        </p>
        <div className="grid grid-cols-2 gap-3">
          <Field label="BSR code" htmlFor="ch-bsr" hint="7 digits" error={errors.bsr_code}>
            <Input
              id="ch-bsr"
              inputMode="numeric"
              maxLength={7}
              value={bsr}
              onChange={(e) => setBsr(e.target.value.replace(/\D/g, ""))}
            />
          </Field>
          <Field label="Challan no." htmlFor="ch-serial" hint="5 digits" error={errors.challan_serial}>
            <Input
              id="ch-serial"
              inputMode="numeric"
              maxLength={5}
              value={serial}
              onChange={(e) => setSerial(e.target.value.replace(/\D/g, ""))}
            />
          </Field>
          <Field label="Deposited on" htmlFor="ch-date" error={errors.deposit_date}>
            <Input
              id="ch-date"
              type="date"
              value={date}
              max={todayIso()}
              onChange={(e) => setDate(e.target.value)}
            />
          </Field>
          <Field label="Amount" htmlFor="ch-amount" hint="With any interest" error={errors.amount}>
            <Input
              id="ch-amount"
              type="number"
              min={0}
              step="0.01"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </Field>
        </div>
        {banking && (
          <AccountSelect
            id="challan-paid-from"
            label="Paid from"
            accounts={accounts.data}
            value={chosen}
            onChange={setAccount}
            currency={r.currency}
          />
        )}
        <Button type="submit" disabled={pending || bsr.length !== 7 || serial.length !== 5}>
          {pending ? "Saving…" : "Record challan"}
        </Button>
      </form>
    </Panel>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-[11px] text-faint">{label}</dt>
      <dd className="tabular-nums text-fg">{children}</dd>
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[6.5rem_1fr] gap-3">
      <dt className="text-faint">{label}</dt>
      <dd className="break-words text-fg">{children || "—"}</dd>
    </div>
  );
}
