import { Badge } from "@/components/ui/badge";
import type { ExpenseStatus, InvoiceStatus, PaymentStatus } from "@/lib/api/finance";

type Tone = "neutral" | "accent" | "positive" | "negative";

const STATUS: Record<InvoiceStatus | ExpenseStatus | PaymentStatus, [string, Tone]> = {
  DRAFT: ["Draft", "neutral"],
  PENDING_APPROVAL: ["Awaiting approval", "accent"],
  APPROVED: ["Approved", "positive"],
  SENT: ["Sent", "neutral"],
  PARTIALLY_PAID: ["Part paid", "accent"],
  PAID: ["Paid", "positive"],
  OVERDUE: ["Overdue", "negative"],
  CANCELLED: ["Cancelled", "neutral"],
  UNPAID: ["Unpaid", "neutral"],
};

export function statusLabel(status: keyof typeof STATUS): string {
  return STATUS[status][0];
}

export function StatusBadge({ status }: { status: keyof typeof STATUS }) {
  const [label, tone] = STATUS[status];
  return <Badge tone={tone}>{label}</Badge>;
}
