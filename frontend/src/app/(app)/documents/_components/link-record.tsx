"use client";

import { useState } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization } from "@/components/session/session-provider";
import { Button } from "@/components/ui/button";
import { Field, Select } from "@/components/ui/field";
import { Panel } from "@/components/ui/panel";
import { documentsApi, type FinanceDocument, type LinkedEntity } from "@/lib/api/documents";
import { financeApi } from "@/lib/api/finance";
import { formatDate } from "@/lib/locale";
import { formatMoney } from "@/lib/money";
import { useResource } from "@/lib/use-resource";

interface Option {
  id: string;
  label: string;
}

/** Attach the document to a record that already exists (no new record). */
export function LinkRecord({ doc, onLinked }: { doc: FinanceDocument; onLinked: () => void }) {
  const org = useOrganization();
  const [entity, setEntity] = useState<LinkedEntity>(
    doc.category === "sales_invoice" ? "invoice" : "expense",
  );
  const [recordId, setRecordId] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);

  // Only records without a document can take this one.
  const options = useResource<Option[]>(
    async () =>
      entity === "expense"
        ? (await financeApi.listExpenses(org.id))
            .filter((e) => !e.document_id && e.status !== "CANCELLED")
            .map((e) => ({
              id: e.id,
              label: `${formatDate(e.expense_date)} · ${e.vendor?.name ?? e.category} · ${formatMoney(e.total, e.currency)}${e.reference ? ` · #${e.reference}` : ""}`,
            }))
        : (await financeApi.listInvoices(org.id))
            .filter((i) => !i.document_id && i.status !== "CANCELLED")
            .map((i) => ({
              id: i.id,
              label: `${i.invoice_number} · ${i.customer?.name ?? "—"} · ${formatMoney(i.total, i.currency)}`,
            })),
    `${org.id}:${entity}`,
  );

  async function link() {
    setPending(true);
    setError(null);
    try {
      await documentsApi.link(org.id, doc.id, entity, recordId, doc.version);
      onLinked();
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  return (
    <Panel title="Attach to an existing record">
      <div className="flex flex-col gap-4">
        <div className="grid gap-4 sm:grid-cols-[10rem_1fr_auto] sm:items-end">
          <Field label="Type" htmlFor="link-entity">
            <Select
              id="link-entity"
              value={entity}
              onChange={(e) => {
                setEntity(e.target.value as LinkedEntity);
                setRecordId("");
              }}
            >
              <option value="expense">Expense</option>
              <option value="invoice">Invoice</option>
            </Select>
          </Field>
          <Field label="Record" htmlFor="link-record">
            <Select id="link-record" value={recordId} onChange={(e) => setRecordId(e.target.value)}>
              <option value="">
                {options.data
                  ? options.data.length
                    ? "Choose…"
                    : `No ${entity}s without a document`
                  : "Loading…"}
              </option>
              {options.data?.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.label}
                </option>
              ))}
            </Select>
          </Field>
          <Button variant="secondary" disabled={pending || !recordId} onClick={() => void link()}>
            Attach
          </Button>
        </div>
        <ApiErrorAlert error={error ?? options.error} />
      </div>
    </Panel>
  );
}
