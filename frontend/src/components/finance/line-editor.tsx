"use client";

import { Input } from "@/components/ui/field";
import type { Line, LineInput } from "@/lib/api/finance";
import { cn } from "@/lib/cn";
import { lineAmounts, sumAmounts } from "@/lib/decimal";
import { formatMoney } from "@/lib/money";

export interface LineDraft extends LineInput {
  key: string; // React key only; never sent
}

export function newLine(): LineDraft {
  return { key: crypto.randomUUID(), description: "", quantity: "1", unit_price: "", tax_rate: "0" };
}

export function linesFrom(lines: Line[] | null): LineDraft[] {
  return lines?.length
    ? lines.map((l) => ({
        key: l.id,
        description: l.description,
        quantity: l.quantity,
        unit_price: l.unit_price,
        tax_rate: l.tax_rate,
      }))
    : [newLine()];
}

/** Editable lines from plain inputs (e.g. a document's proposed lines). */
export function linesFromInputs(lines: LineInput[] | undefined): LineDraft[] {
  return lines?.length ? lines.map((l) => ({ ...newLine(), ...l })) : [newLine()];
}

export function toLineInputs(lines: LineDraft[]): LineInput[] {
  return lines.map(({ description, quantity, unit_price, tax_rate }) => ({
    description: description.trim(),
    quantity: quantity.trim(),
    unit_price: unit_price.trim(),
    tax_rate: tax_rate.trim() || "0",
  }));
}

interface LineEditorProps {
  lines: LineDraft[];
  onChange: (lines: LineDraft[]) => void;
  currency: string;
  minorUnits: number;
  /** Field errors from the API, keyed like "lines.0.unit_price". */
  errors?: Record<string, string>;
  disabled?: boolean;
}

const cell = "h-9 px-2 text-[13px]";
const number = cn(cell, "text-right tabular-nums");

/** Editable invoice / expense lines with an exact live preview of every amount. */
export function LineEditor({
  lines,
  onChange,
  currency,
  minorUnits,
  errors = {},
  disabled,
}: LineEditorProps) {
  const amounts = lines.map((l) => lineAmounts(l.quantity, l.unit_price, l.tax_rate, minorUnits));
  const complete = amounts.every(Boolean);
  const totals = complete
    ? {
        subtotal: sumAmounts(amounts.map((a) => a!.subtotal), minorUnits),
        tax: sumAmounts(amounts.map((a) => a!.tax), minorUnits),
        total: sumAmounts(amounts.map((a) => a!.total), minorUnits),
      }
    : null;

  function update(index: number, patch: Partial<LineDraft>) {
    onChange(lines.map((l, i) => (i === index ? { ...l, ...patch } : l)));
  }

  const lineErrors = Object.entries(errors)
    .filter(([k]) => k.startsWith("lines"))
    .map(([k, msg]) => {
      const [, index, field] = k.split(".");
      return index === undefined ? msg : `Line ${Number(index) + 1}${field ? ` (${field.replace("_", " ")})` : ""}: ${msg}`;
    });

  return (
    <div className="flex flex-col gap-3">
      <div className="overflow-x-auto border border-line">
        <table className="w-full min-w-[640px] border-collapse text-[13px]">
          <thead>
            <tr className="text-[10px] uppercase tracking-[0.16em] text-faint">
              <th className="h-9 border-b border-line px-3 text-left font-normal">Description</th>
              <th className="w-20 border-b border-line px-3 text-right font-normal">Qty</th>
              <th className="w-32 border-b border-line px-3 text-right font-normal">Unit price</th>
              <th className="w-20 border-b border-line px-3 text-right font-normal">Tax %</th>
              <th className="w-36 border-b border-line px-3 text-right font-normal">Amount</th>
              <th className="w-10 border-b border-line" aria-label="Remove" />
            </tr>
          </thead>
          <tbody>
            {lines.map((line, i) => (
              <tr key={line.key} className="border-b border-line last:border-b-0">
                <td className="p-1.5">
                  <Input
                    aria-label={`Line ${i + 1} description`}
                    className={cell}
                    value={line.description}
                    onChange={(e) => update(i, { description: e.target.value })}
                    placeholder="What was sold or bought"
                    maxLength={500}
                    disabled={disabled}
                  />
                </td>
                <td className="p-1.5">
                  <Input
                    aria-label={`Line ${i + 1} quantity`}
                    className={number}
                    inputMode="decimal"
                    value={line.quantity}
                    onChange={(e) => update(i, { quantity: e.target.value })}
                    disabled={disabled}
                  />
                </td>
                <td className="p-1.5">
                  <Input
                    aria-label={`Line ${i + 1} unit price`}
                    className={number}
                    inputMode="decimal"
                    value={line.unit_price}
                    onChange={(e) => update(i, { unit_price: e.target.value })}
                    placeholder="0.00"
                    disabled={disabled}
                  />
                </td>
                <td className="p-1.5">
                  <Input
                    aria-label={`Line ${i + 1} tax rate`}
                    className={number}
                    inputMode="decimal"
                    value={line.tax_rate}
                    onChange={(e) => update(i, { tax_rate: e.target.value })}
                    disabled={disabled}
                  />
                </td>
                <td className="px-3 text-right tabular-nums text-muted">
                  {amounts[i] ? formatMoney(amounts[i]!.total, currency) : "—"}
                </td>
                <td className="px-1 text-center">
                  <button
                    type="button"
                    aria-label={`Remove line ${i + 1}`}
                    onClick={() => onChange(lines.filter((_, j) => j !== i))}
                    disabled={disabled || lines.length === 1}
                    className="h-8 w-8 text-faint transition-colors hover:text-negative disabled:opacity-30 disabled:hover:text-faint"
                  >
                    ×
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {lineErrors.length > 0 && (
        <ul className="flex flex-col gap-1 text-[12px] text-negative">
          {lineErrors.map((e) => (
            <li key={e}>{e}</li>
          ))}
        </ul>
      )}

      <div className="flex flex-wrap items-start justify-between gap-6">
        <button
          type="button"
          onClick={() => onChange([...lines, newLine()])}
          disabled={disabled || lines.length >= 200}
          className="h-9 border border-dashed border-line-strong px-4 text-[12px] text-muted transition-colors hover:border-accent hover:text-fg disabled:opacity-40"
        >
          + Add line
        </button>

        <dl className="grid min-w-64 grid-cols-[1fr_auto] gap-x-8 gap-y-2 text-[13px]">
          <dt className="text-muted">Subtotal</dt>
          <dd className="text-right tabular-nums">
            {totals ? formatMoney(totals.subtotal, currency) : "—"}
          </dd>
          <dt className="text-muted">Tax</dt>
          <dd className="text-right tabular-nums">
            {totals ? formatMoney(totals.tax, currency) : "—"}
          </dd>
          <dt className="border-t border-line pt-2 text-fg">Total</dt>
          <dd className="border-t border-line pt-2 text-right text-[15px] font-medium tabular-nums">
            {totals ? formatMoney(totals.total, currency) : "—"}
          </dd>
        </dl>
      </div>
    </div>
  );
}
