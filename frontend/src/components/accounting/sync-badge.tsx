import { Badge } from "@/components/ui/badge";
import type { SyncStatus } from "@/lib/api/accounting";

const STATUS: Record<SyncStatus, [string, "neutral" | "accent" | "positive" | "negative"]> = {
  PENDING: ["Sending", "accent"],
  SYNCED: ["In the books", "positive"],
  FAILED: ["Failed", "negative"],
  VOIDED: ["Voided", "neutral"],
};

export function SyncBadge({ status }: { status: SyncStatus }) {
  const [label, tone] = STATUS[status];
  return <Badge tone={tone}>{label}</Badge>;
}
