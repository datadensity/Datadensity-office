"use client";

import Link from "next/link";
import { useState } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Money } from "@/components/finance/money";
import { StatusBadge } from "@/components/finance/status-badge";
import { useOrganization } from "@/components/session/session-provider";
import { ButtonLink } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/field";
import { Segmented } from "@/components/ui/segmented";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { financeApi, type InvoiceStatus } from "@/lib/api/finance";
import { formatDate } from "@/lib/locale";
import { isZero } from "@/lib/money";
import { useDebounced } from "@/lib/use-debounced";
import { useResource } from "@/lib/use-resource";

const FILTERS = [
  { value: "", label: "All" },
  { value: "DRAFT", label: "Drafts" },
  { value: "PENDING_APPROVAL", label: "Awaiting approval" },
  { value: "SENT", label: "Sent" },
  { value: "OVERDUE", label: "Overdue" },
  { value: "PAID", label: "Paid" },
] as const;

type Filter = (typeof FILTERS)[number]["value"];

export function InvoicesView() {
  const org = useOrganization();
  const [status, setStatus] = useState<Filter>("");
  const [q, setQ] = useState("");
  const query = useDebounced(q.trim());
  const invoices = useResource(
    () =>
      financeApi.listInvoices(org.id, { q: query, status: (status || undefined) as InvoiceStatus }),
    JSON.stringify([org.id, status, query]),
  );
  const filtered = Boolean(status || query);

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <Segmented label="Status" options={FILTERS} value={status} onChange={setStatus} />
        <div className="flex items-center gap-3">
          <Input
            type="search"
            aria-label="Search invoices"
            placeholder="Number or customer"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            className="w-56"
          />
          <ButtonLink href="/invoices/new">New invoice</ButtonLink>
        </div>
      </div>

      <ApiErrorAlert error={invoices.error} />

      {invoices.data?.length === 0 ? (
        <EmptyState
          title={filtered ? "No invoices match" : "No invoices yet"}
          description={
            filtered
              ? "Try another filter or search."
              : "Create a draft, then submit it for approval and mark it sent. Every step is recorded in your spreadsheet."
          }
          action={
            !filtered && (
              <ButtonLink href="/invoices/new" variant="secondary">
                Create invoice
              </ButtonLink>
            )
          }
        />
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Number</Th>
              <Th>Customer</Th>
              <Th>Issued</Th>
              <Th>Due</Th>
              <Th>Status</Th>
              <Th align="right">Total</Th>
              <Th align="right">Balance</Th>
            </tr>
          </thead>
          <tbody>
            {invoices.data?.map((i) => (
              <Tr key={i.id}>
                <Td>
                  <Link
                    href={`/invoices/${i.id}`}
                    className="text-fg underline-offset-4 hover:text-accent hover:underline"
                  >
                    {i.invoice_number}
                  </Link>
                </Td>
                <Td className="text-muted">{i.customer?.name ?? "—"}</Td>
                <Td className="text-muted">{formatDate(i.issue_date)}</Td>
                <Td className={i.status === "OVERDUE" ? "text-negative" : "text-muted"}>
                  {formatDate(i.due_date)}
                </Td>
                <Td>
                  <StatusBadge status={i.status} />
                </Td>
                <Td align="right">
                  <Money amount={i.total} currency={i.currency} />
                </Td>
                <Td align="right" className="text-muted">
                  {isZero(i.balance_due) || i.status === "CANCELLED" ? (
                    "—"
                  ) : (
                    <Money amount={i.balance_due} currency={i.currency} />
                  )}
                </Td>
              </Tr>
            ))}
            {!invoices.data && !invoices.error && (
              <Tr>
                <Td colSpan={7} className="text-muted">
                  Loading…
                </Td>
              </Tr>
            )}
          </tbody>
        </Table>
      )}
    </div>
  );
}
