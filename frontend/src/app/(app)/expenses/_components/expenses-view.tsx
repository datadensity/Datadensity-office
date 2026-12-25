"use client";

import Link from "next/link";
import { useState } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Money } from "@/components/finance/money";
import { StatusBadge } from "@/components/finance/status-badge";
import { useFinanceReference } from "@/components/finance/use-finance-reference";
import { useOrganization } from "@/components/session/session-provider";
import { ButtonLink } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Input, Select } from "@/components/ui/field";
import { Segmented } from "@/components/ui/segmented";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { financeApi, type ExpenseStatus } from "@/lib/api/finance";
import { formatDate } from "@/lib/locale";
import { useDebounced } from "@/lib/use-debounced";
import { useResource } from "@/lib/use-resource";

const FILTERS = [
  { value: "", label: "All" },
  { value: "DRAFT", label: "Drafts" },
  { value: "PENDING_APPROVAL", label: "Awaiting approval" },
  { value: "APPROVED", label: "Approved" },
] as const;

type Filter = (typeof FILTERS)[number]["value"];

export function ExpensesView() {
  const org = useOrganization();
  const reference = useFinanceReference();
  const [status, setStatus] = useState<Filter>("");
  const [category, setCategory] = useState("");
  const [q, setQ] = useState("");
  const query = useDebounced(q.trim());
  const expenses = useResource(
    () =>
      financeApi.listExpenses(org.id, {
        q: query,
        category,
        status: (status || undefined) as ExpenseStatus,
      }),
    JSON.stringify([org.id, status, category, query]),
  );
  const filtered = Boolean(status || category || query);

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <Segmented label="Status" options={FILTERS} value={status} onChange={setStatus} />
        <div className="flex flex-wrap items-center gap-3">
          <Select
            aria-label="Category"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="w-56"
          >
            <option value="">All categories</option>
            {reference?.expense_categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </Select>
          <Input
            type="search"
            aria-label="Search expenses"
            placeholder="Vendor, bill number, description"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            className="w-64"
          />
          <ButtonLink href="/expenses/new">Record expense</ButtonLink>
        </div>
      </div>

      <ApiErrorAlert error={expenses.error} />

      {expenses.data?.length === 0 ? (
        <EmptyState
          title={filtered ? "No expenses match" : "No expenses yet"}
          description={
            filtered
              ? "Try another filter or search."
              : "Record a bill or receipt. Datadensity office warns you if it looks like one you already have."
          }
          action={
            !filtered && (
              <ButtonLink href="/expenses/new" variant="secondary">
                Record expense
              </ButtonLink>
            )
          }
        />
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Date</Th>
              <Th>Vendor</Th>
              <Th>Category</Th>
              <Th>Receipt</Th>
              <Th>Status</Th>
              <Th>Payment</Th>
              <Th align="right">Total</Th>
            </tr>
          </thead>
          <tbody>
            {expenses.data?.map((e) => (
              <Tr key={e.id}>
                <Td>
                  <Link
                    href={`/expenses/${e.id}`}
                    className="text-fg underline-offset-4 hover:text-accent hover:underline"
                  >
                    {formatDate(e.expense_date)}
                  </Link>
                </Td>
                <Td className="text-muted">
                  {e.vendor?.name ?? e.description ?? "—"}
                  {e.reference && <span className="ml-2 text-faint">#{e.reference}</span>}
                </Td>
                <Td className="text-muted">{e.category}</Td>
                <Td>
                  {e.document_id ? (
                    <Link
                      href={`/documents/${e.document_id}`}
                      className="text-[12px] text-accent underline-offset-4 hover:underline"
                    >
                      ■ View
                    </Link>
                  ) : (
                    <span className="text-[12px] text-faint">None</span>
                  )}
                </Td>
                <Td>
                  <StatusBadge status={e.status} />
                </Td>
                <Td>
                  <StatusBadge status={e.payment_status} />
                </Td>
                <Td align="right">
                  <Money amount={e.total} currency={e.currency} />
                </Td>
              </Tr>
            ))}
            {!expenses.data && !expenses.error && (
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
