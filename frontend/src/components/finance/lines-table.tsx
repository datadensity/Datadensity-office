import type { Line } from "@/lib/api/finance";
import { Money } from "./money";

interface LinesTableProps {
  lines: Line[];
  currency: string;
  subtotal: string;
  taxTotal: string;
  total: string;
}

/** Read-only lines and totals, laid out like the document itself. */
export function LinesTable({ lines, currency, subtotal, taxTotal, total }: LinesTableProps) {
  return (
    <div className="flex flex-col gap-6">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[560px] border-collapse text-[13px]">
          <thead>
            <tr className="text-[10px] uppercase tracking-[0.16em] text-faint">
              <th className="h-9 border-b border-line text-left font-normal">Description</th>
              <th className="border-b border-line px-3 text-right font-normal">Qty</th>
              <th className="border-b border-line px-3 text-right font-normal">Unit price</th>
              <th className="border-b border-line px-3 text-right font-normal">Tax</th>
              <th className="border-b border-line text-right font-normal">Amount</th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l) => (
              <tr key={l.id} className="border-b border-line">
                <td className="py-3 pr-3 text-fg">{l.description}</td>
                <td className="px-3 text-right tabular-nums text-muted">{l.quantity}</td>
                <td className="px-3 text-right text-muted">
                  <Money amount={l.unit_price} currency={currency} />
                </td>
                <td className="px-3 text-right tabular-nums text-muted">{l.tax_rate}%</td>
                <td className="text-right">
                  <Money amount={l.line_total} currency={currency} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <dl className="ml-auto grid min-w-64 grid-cols-[1fr_auto] gap-x-10 gap-y-2 text-[13px]">
        <dt className="text-muted">Subtotal</dt>
        <dd className="text-right">
          <Money amount={subtotal} currency={currency} />
        </dd>
        <dt className="text-muted">Tax</dt>
        <dd className="text-right">
          <Money amount={taxTotal} currency={currency} />
        </dd>
        <dt className="border-t border-line pt-2 text-fg">Total</dt>
        <dd className="border-t border-line pt-2 text-right text-[16px] font-medium">
          <Money amount={total} currency={currency} />
        </dd>
      </dl>
    </div>
  );
}
