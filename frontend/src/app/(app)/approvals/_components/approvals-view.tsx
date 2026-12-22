"use client";

import Link from "next/link";
import { useState } from "react";
import { ApprovalStatusBadge } from "@/components/approvals/approval-status";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Money } from "@/components/finance/money";
import { useOrganization } from "@/components/session/session-provider";
import { EmptyState } from "@/components/ui/empty-state";
import { Segmented } from "@/components/ui/segmented";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { actorName, approvalsApi, type ApprovalGroup } from "@/lib/api/approvals";
import { canApprove } from "@/lib/api/organizations";
import { formatDate } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

const GROUPS = [
  { value: "open", label: "Waiting" },
  { value: "approved", label: "Approved" },
  { value: "rejected", label: "Rejected" },
  { value: "execution", label: "Not applied" },
  { value: "all", label: "History" },
] as const satisfies readonly { value: ApprovalGroup; label: string }[];

const EMPTY: Record<ApprovalGroup, [string, string]> = {
  open: [
    "Nothing waiting",
    "Submit an invoice or expense for approval and it appears here until an authorised person decides.",
  ],
  approved: [
    "Nothing approved yet",
    "Approved requests stay here, whether they have been applied to your books or not.",
  ],
  rejected: ["Nothing rejected", "Rejected requests are kept here with the reason given."],
  execution: [
    "Everything approved has been applied",
    "If applying an approval to your spreadsheet fails, it waits here and is retried automatically.",
  ],
  closed: ["No decisions yet", "Approved, rejected and withdrawn requests are kept here."],
  all: [
    "No approval requests yet",
    "Every request ever submitted, with each decision, is kept here.",
  ],
};

export function ApprovalsView() {
  const org = useOrganization();
  const [group, setGroup] = useState<ApprovalGroup>("open");
  const approvals = useResource(
    () => approvalsApi.list(org.id, { group }),
    JSON.stringify([org.id, group]),
  );
  const [title, description] = EMPTY[group];
  // Once decided, who decided and when matters more than who submitted.
  const decided = group !== "open";

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <Segmented label="Requests" options={GROUPS} value={group} onChange={setGroup} />
        <p className="text-[12px] text-faint">
          {canApprove(org)
            ? org.self_approval
              ? "You can approve, including what you submit."
              : "You can approve what others submit."
            : "You can submit and follow requests; approvers decide."}
        </p>
      </div>

      <ApiErrorAlert error={approvals.error} />

      {approvals.data?.length === 0 ? (
        <EmptyState title={title} description={description} />
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Request</Th>
              <Th>Submitted by</Th>
              <Th>{decided ? "Decided" : "Submitted"}</Th>
              <Th>Status</Th>
              <Th align="right">Amount</Th>
            </tr>
          </thead>
          <tbody>
            {approvals.data?.map((a) => (
              <Tr key={a.id}>
                <Td>
                  <Link
                    href={`/approvals/${a.id}`}
                    className="text-fg underline-offset-4 hover:text-accent hover:underline"
                  >
                    {a.summary}
                  </Link>
                </Td>
                <Td className="text-muted">{actorName(a.proposed_by)}</Td>
                <Td className="text-muted">
                  {decided && a.decided_at ? (
                    <span title={a.reason ?? undefined}>
                      {formatDate(a.decided_at)}
                      {a.decided_by && ` · ${actorName(a.decided_by)}`}
                    </span>
                  ) : (
                    formatDate(a.submitted_at)
                  )}
                </Td>
                <Td>
                  <ApprovalStatusBadge status={a.status} />
                </Td>
                <Td align="right">
                  {a.total && a.currency ? <Money amount={a.total} currency={a.currency} /> : "—"}
                </Td>
              </Tr>
            ))}
            {!approvals.data && !approvals.error && (
              <Tr>
                <Td colSpan={5} className="text-muted">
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
