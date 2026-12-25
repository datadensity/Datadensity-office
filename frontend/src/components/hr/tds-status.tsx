import { Badge } from "@/components/ui/badge";
import { TDS_STATUS_LABEL, type PayrollStatus, type TdsStatus } from "@/lib/api/payroll";

const TDS_TONE = { HELD: "positive", NIL: "neutral", NOT_HELD: "negative" } as const;

/** Whether TDS was held on a payslip (D-051). */
export function TdsStatusBadge({ status }: { status: TdsStatus }) {
  return <Badge tone={TDS_TONE[status]}>{TDS_STATUS_LABEL[status]}</Badge>;
}

const RUN_TONE = { DRAFT: "accent", APPROVED: "neutral", PAID: "positive" } as const;
const RUN_LABEL: Record<PayrollStatus, string> = {
  DRAFT: "Draft",
  APPROVED: "Approved",
  PAID: "Paid",
};

export function RunStatusBadge({ status }: { status: PayrollStatus }) {
  return <Badge tone={RUN_TONE[status]}>{RUN_LABEL[status]}</Badge>;
}
