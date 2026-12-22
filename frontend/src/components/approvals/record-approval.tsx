"use client";

import Link from "next/link";
import { ApprovalStatusBadge } from "@/components/approvals/approval-status";
import { useOrganization } from "@/components/session/session-provider";
import { buttonClass } from "@/components/ui/button";
import { Panel } from "@/components/ui/panel";
import { actorName, approvalsApi } from "@/lib/api/approvals";
import { formatDate } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

/**
 * On a record's page: its latest approval request, if any. Refetched whenever
 * the record's version changes (a submit, approval or return to draft).
 */
export function RecordApproval({ entityId, version }: { entityId: string; version: number }) {
  const org = useOrganization();
  const requests = useResource(
    () => approvalsApi.list(org.id, { entity_id: entityId }),
    `${org.id}:${entityId}:${version}`,
  );
  const latest = requests.data?.[0];
  if (!latest) return null;
  const waiting = latest.status === "PENDING_APPROVAL";
  return (
    <Panel title="Approval" action={<ApprovalStatusBadge status={latest.status} />}>
      <div className="flex flex-col gap-3 text-[13px]">
        <p className="text-muted">
          Submitted by {actorName(latest.proposed_by)} on {formatDate(latest.submitted_at)}
          {latest.decided_by &&
            `; ${latest.decision === "REJECTED" ? "rejected" : "approved"} by ${actorName(latest.decided_by)}`}
          .
        </p>
        {latest.reason && <p className="text-fg">{latest.reason}</p>}
        <Link
          href={`/approvals/${latest.id}`}
          className={buttonClass(waiting ? "primary" : "secondary", "mt-2 w-full")}
        >
          {waiting ? "Review request" : "Open request"}
        </Link>
      </div>
    </Panel>
  );
}
