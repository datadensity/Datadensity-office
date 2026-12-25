import { Badge } from "@/components/ui/badge";
import type { Employee } from "@/lib/api/hr";

/** Active, invited (link still valid) or invited with an expired link. */
export function EmployeeStatus({ employee }: { employee: Employee }) {
  if (employee.status === "ACTIVE") return <Badge tone="positive">Active</Badge>;
  if (employee.link_expired) return <Badge tone="negative">Link expired</Badge>;
  return <Badge tone="accent">Invited</Badge>;
}
