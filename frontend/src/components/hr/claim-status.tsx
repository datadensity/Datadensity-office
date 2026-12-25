import { Badge } from "@/components/ui/badge";
import { CLAIM_STATUS_LABEL, type ClaimStatus } from "@/lib/api/hr";

const TONE = {
  SUBMITTED: "accent",
  APPROVED: "neutral",
  PAID: "positive",
  REJECTED: "negative",
  WITHDRAWN: "neutral",
} as const;

export function ClaimStatusBadge({ status }: { status: ClaimStatus }) {
  return <Badge tone={TONE[status]}>{CLAIM_STATUS_LABEL[status]}</Badge>;
}
