import { Badge } from "@/components/ui/badge";
import type { ApprovalStatus } from "@/lib/api/approvals";

type Tone = "neutral" | "accent" | "positive" | "negative";

const STATUS: Record<ApprovalStatus, [string, Tone]> = {
  RECEIVED: ["Received", "neutral"],
  PROCESSING: ["Processing", "neutral"],
  PROPOSED: ["Proposed", "neutral"],
  PENDING_APPROVAL: ["Waiting", "accent"],
  APPROVED: ["Approved", "positive"],
  EXECUTING: ["Applying", "accent"],
  EXECUTION_FAILED: ["Failed", "negative"],
  COMPLETED: ["Done", "positive"],
  REJECTED: ["Rejected", "negative"],
  WITHDRAWN: ["Withdrawn", "neutral"],
  SUPERSEDED: ["Outdated", "neutral"],
};

export const approvalStatusLabel = (status: ApprovalStatus) => STATUS[status][0];

export function ApprovalStatusBadge({ status }: { status: ApprovalStatus }) {
  const [label, tone] = STATUS[status];
  return <Badge tone={tone}>{label}</Badge>;
}
