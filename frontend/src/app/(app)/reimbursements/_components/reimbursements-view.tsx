"use client";

import Link from "next/link";
import { useState } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Money } from "@/components/finance/money";
import { ClaimStatusBadge } from "@/components/hr/claim-status";
import { useOrganization } from "@/components/session/session-provider";
import { EmptyState } from "@/components/ui/empty-state";
import { Segmented } from "@/components/ui/segmented";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { reimbursementsApi, type ClaimStatus } from "@/lib/api/hr";
import { formatDate } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

type Filter = Exclude<ClaimStatus, "WITHDRAWN"> | "ALL";

const FILTERS: readonly { value: Filter; label: string }[] = [
  { value: "SUBMITTED", label: "Waiting" },
  { value: "APPROVED", label: "To pay" },
  { value: "PAID", label: "Paid" },
  { value: "REJECTED", label: "Rejected" },
  { value: "ALL", label: "All" },
];

const EMPTY: Record<Filter, string> = {
  SUBMITTED: "No claims are waiting for you.",
  APPROVED: "Every approved claim has been paid.",
  PAID: "No claims have been paid yet.",
  REJECTED: "No claims have been rejected.",
  ALL: "No claims yet.",
};

export function ReimbursementsView() {
  const org = useOrganization();
  const [filter, setFilter] = useState<Filter>("SUBMITTED");
  const claims = useResource(
    () => reimbursementsApi.list(org.id, filter === "ALL" ? undefined : filter),
    `claims:${org.id}:${filter}`,
  );

  return (
    <div className="flex flex-col gap-6">
      <Segmented label="Show" options={FILTERS} value={filter} onChange={setFilter} />
      <ApiErrorAlert error={claims.error} />
      {!claims.data ? (
        !claims.error && <p className="text-[13px] text-muted">Loading…</p>
      ) : claims.data.length === 0 ? (
        <EmptyState
          title={EMPTY[filter]}
          description="Employees claim expenses in the employee portal with their employee code and PIN, attaching the receipt. Claims show up here for you to approve or reject; approved claims become expenses in your books, ready to pay."
        />
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Claim</Th>
              <Th>Employee</Th>
              <Th>Spent on</Th>
              <Th>Category</Th>
              <Th align="right">Amount</Th>
              <Th>Status</Th>
            </tr>
          </thead>
          <tbody>
            {claims.data.map((c) => (
              <Tr key={c.id}>
                <Td className="font-mono text-[12px] text-accent">
                  <Link href={`/reimbursements/${c.id}`} className="hover:underline">
                    {c.claim_number}
                  </Link>
                </Td>
                <Td>
                  <Link href={`/reimbursements/${c.id}`} className="text-fg hover:text-accent">
                    {c.employee_name}
                  </Link>
                  <span className="ml-2 font-mono text-[11px] text-faint">{c.employee_code}</span>
                </Td>
                <Td className="text-muted">{formatDate(c.expense_date)}</Td>
                <Td className="max-w-64 truncate text-muted" title={c.description}>
                  {c.category}
                  <span className="text-faint"> · {c.description}</span>
                </Td>
                <Td align="right">
                  <Money amount={c.amount} currency={c.currency} />
                </Td>
                <Td>
                  <span className="flex items-center gap-2">
                    <ClaimStatusBadge status={c.status} />
                    {!c.has_receipt && <span className="text-[11px] text-faint">no receipt</span>}
                  </span>
                </Td>
              </Tr>
            ))}
          </tbody>
        </Table>
      )}
    </div>
  );
}
