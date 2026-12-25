"use client";

import { useState, type FormEvent } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization } from "@/components/session/session-provider";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { Panel } from "@/components/ui/panel";
import { hrFieldErrors, type Employee } from "@/lib/api/hr";
import { monthOf, payrollApi, taxYearOf } from "@/lib/api/payroll";
import { formatMoney } from "@/lib/money";

const yearLabel = (y: number) => `${y}-${String((y + 1) % 100).padStart(2, "0")}`;

/**
 * Salary and TDS earlier in the tax year, before Datadensity office ran payroll:
 * another employer, or months paid by hand (D-051). Payroll counts them so
 * the year's TDS comes out right.
 */
export function OpeningPanel({
  employee: e,
  currency,
  onChanged,
}: {
  employee: Employee;
  currency: string;
  onChanged: () => void;
}) {
  const org = useOrganization();
  const current = taxYearOf(monthOf(new Date()));
  const matches = e.opening_tax_year === current;
  const [editing, setEditing] = useState(false);
  const [gross, setGross] = useState(matches ? (e.opening_gross ?? "") : "");
  const [tds, setTds] = useState(matches ? (e.opening_tds ?? "") : "");
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const errors = hrFieldErrors(error);

  async function save(ev: FormEvent) {
    ev.preventDefault();
    setPending(true);
    setError(null);
    try {
      await payrollApi.setOpening(org.id, e.id, {
        version: e.version,
        tax_year: current,
        gross: gross || "0",
        tds: tds || "0",
      });
      setEditing(false);
      onChanged();
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  return (
    <Panel
      title={`Earlier this tax year · ${yearLabel(current)}`}
      action={
        !editing && (
          <button
            type="button"
            className="text-[12px] text-accent hover:underline"
            onClick={() => setEditing(true)}
          >
            {matches ? "Change" : "Add"}
          </button>
        )
      }
    >
      {editing ? (
        <form onSubmit={save} className="flex flex-col gap-4">
          <ApiErrorAlert error={error} />
          <p className="text-[12px] leading-relaxed text-muted">
            Salary and TDS since 1 April that Datadensity office did not pay: from a previous employer
            (Form 12B) or months you paid by hand. Payroll counts them in the year&rsquo;s tax.
          </p>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Salary" htmlFor="op-gross" error={errors.gross}>
              <Input
                id="op-gross"
                type="number"
                min={0}
                step="0.01"
                value={gross}
                onChange={(x) => setGross(x.target.value)}
              />
            </Field>
            <Field label="TDS deducted" htmlFor="op-tds" error={errors.tds ?? errors.form}>
              <Input
                id="op-tds"
                type="number"
                min={0}
                step="0.01"
                value={tds}
                onChange={(x) => setTds(x.target.value)}
              />
            </Field>
          </div>
          <div className="flex gap-3">
            <Button type="submit" disabled={pending}>
              {pending ? "Saving…" : "Save"}
            </Button>
            <Button variant="ghost" onClick={() => setEditing(false)}>
              Cancel
            </Button>
          </div>
        </form>
      ) : matches ? (
        <dl className="flex flex-col gap-3 text-[13px]">
          <div className="grid grid-cols-[6.5rem_1fr] gap-3">
            <dt className="text-faint">Salary</dt>
            <dd className="tabular-nums text-fg">{formatMoney(e.opening_gross ?? "0", currency)}</dd>
          </div>
          <div className="grid grid-cols-[6.5rem_1fr] gap-3">
            <dt className="text-faint">TDS</dt>
            <dd className="tabular-nums text-fg">{formatMoney(e.opening_tds ?? "0", currency)}</dd>
          </div>
        </dl>
      ) : (
        <p className="text-[13px] text-muted">
          None. Add salary and TDS from a previous employer or earlier months, if any.
        </p>
      )}
    </Panel>
  );
}
