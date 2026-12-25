import { Badge } from "@/components/ui/badge";
import type { Employee } from "@/lib/api/hr";

/** Active, leaving (an exit is recorded), left, invited, or invited with an expired link. */
export function EmployeeStatus({ employee }: { employee: Employee }) {
  if (employee.status === "EXITED") return <Badge tone="neutral">Left</Badge>;
  if (employee.status === "ACTIVE" && employee.last_working_day)
    return <Badge tone="accent">Leaving</Badge>;
  if (employee.status === "ACTIVE") return <Badge tone="positive">Active</Badge>;
  if (employee.link_expired) return <Badge tone="negative">Link expired</Badge>;
  return <Badge tone="accent">Invited</Badge>;
}
