import { Panel } from "@/components/ui/panel";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { DOCUMENT_TYPE_LABEL, type Extraction, type Review } from "@/lib/api/documents";
import { cn } from "@/lib/cn";
import { readableAmount, readableDate } from "@/lib/readable";

type Kind = "text" | "date" | "amount";

// Shown in this order; empty values are skipped.
const FIELDS: [keyof Extraction, string, Kind][] = [
  ["vendor_name", "Vendor", "text"],
  ["vendor_tax_id", "Vendor tax id", "text"],
  ["vendor_email", "Vendor email", "text"],
  ["customer_name", "Customer", "text"],
  ["customer_tax_id", "Customer tax id", "text"],
  ["customer_email", "Customer email", "text"],
  ["document_number", "Number", "text"],
  ["issue_date", "Issued", "date"],
  ["due_date", "Due", "date"],
  ["currency", "Currency", "text"],
  ["subtotal", "Subtotal", "amount"],
  ["tax_total", "Tax", "amount"],
  ["total", "Total", "amount"],
  ["expense_category", "Category", "text"],
  ["payment_method", "Paid by", "text"],
  ["payment_reference", "Payment reference", "text"],
  ["payment_date", "Paid on", "date"],
  ["amount_paid", "Amount paid", "amount"],
  ["paid_document_number", "Pays invoice", "text"],
];

/** Exactly what the AI read, with the fields the checks flagged marked. */
export function ExtractionPanel({
  extraction: x,
  review,
}: {
  extraction: Extraction;
  review: Review | null;
}) {
  const flagged = new Set(review?.flagged_fields ?? []);
  const show = (value: string, kind: Kind) =>
    kind === "date"
      ? readableDate(value)
      : kind === "amount"
        ? readableAmount(value, x.currency || null)
        : value;
  const rows = FIELDS.filter(([key]) => String(x[key] ?? "").trim());

  return (
    <Panel title="What the document says">
      <div className="flex flex-col gap-6">
        <div className="flex flex-col gap-1">
          <span className="text-[11px] uppercase tracking-[0.16em] text-muted">
            {DOCUMENT_TYPE_LABEL[x.document_type]}
            {flagged.has("document_type") && <Flag />}
          </span>
          {x.summary && <p className="text-[14px] text-fg">{x.summary}</p>}
        </div>

        <dl className="grid gap-x-6 gap-y-4 text-[13px] sm:grid-cols-2">
          {rows.map(([key, label, kind]) => (
            <div key={key} className="flex flex-col gap-1">
              <dt className="text-[11px] uppercase tracking-[0.16em] text-muted">
                {label}
                {flagged.has(key) && <Flag />}
              </dt>
              <dd
                className={cn(
                  "break-words",
                  flagged.has(key) ? "text-accent" : "text-fg",
                  kind === "amount" && "tabular-nums",
                )}
              >
                {show(String(x[key]), kind)}
              </dd>
            </div>
          ))}
        </dl>

        {x.line_items.length > 0 && (
          <Table className={cn(flagged.has("line_items") && "border-accent/60")}>
            <thead>
              <tr>
                <Th>Item</Th>
                <Th align="right">Qty</Th>
                <Th align="right">Unit price</Th>
                <Th align="right">Tax %</Th>
                <Th align="right">Amount</Th>
              </tr>
            </thead>
            <tbody>
              {x.line_items.map((l, i) => (
                <Tr key={i}>
                  <Td>{l.description || "—"}</Td>
                  <Td align="right">{l.quantity || "—"}</Td>
                  <Td align="right">{l.unit_price || "—"}</Td>
                  <Td align="right">{l.tax_rate || "—"}</Td>
                  <Td align="right">{l.amount || "—"}</Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        )}
      </div>
    </Panel>
  );
}

function Flag() {
  return (
    <span className="ml-2 align-middle text-[8px] text-accent" title="Flagged by the checks">
      ■
    </span>
  );
}
