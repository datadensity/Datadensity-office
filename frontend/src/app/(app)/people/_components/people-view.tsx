"use client";

import Link from "next/link";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { EmployeeStatus } from "@/components/hr/employee-status";
import { useOrganization } from "@/components/session/session-provider";
import { ButtonLink } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { hrApi, type Employee } from "@/lib/api/hr";
import { formatDate, formatDateTime } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

export function PeopleView() {
  const org = useOrganization();
  const employees = useResource(() => hrApi.employees(org.id), `employees:${org.id}`);
  const add = <ButtonLink href="/people/new">Add employee</ButtonLink>;

  if (employees.error) return <ApiErrorAlert error={employees.error} />;
  if (!employees.data) return <p className="text-[13px] text-muted">Loading…</p>;

  if (employees.data.length === 0) {
    return (
      <EmptyState
        title="No employees yet"
        description="Add an employee by name and role. Datadensity office makes a link that works once, for 24 hours; you send it to them. They fill in their details, upload their Aadhaar, PAN and a photo, accept the company policies, and get a welcome email with their joining letter and E-ID card."
        action={add}
      />
    );
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex justify-end">{add}</div>
      <Table>
        <thead>
          <tr>
            <Th>Code</Th>
            <Th>Name</Th>
            <Th>Role</Th>
            <Th>Joined</Th>
            <Th>Status</Th>
          </tr>
        </thead>
        <tbody>
          {/* People who have left go to the bottom. */}
          {[...employees.data]
            .sort((a, b) => Number(a.status === "EXITED") - Number(b.status === "EXITED"))
            .map((e) => (
              <Tr key={e.id}>
                <Td className="font-mono text-[12px] text-accent">
                  <Link href={`/people/${e.id}`} className="hover:underline">
                    {e.employee_code}
                  </Link>
                </Td>
                <Td>
                  <Link href={`/people/${e.id}`} className="text-fg hover:text-accent">
                    {e.name}
                  </Link>
                </Td>
                <Td className="text-muted">
                  {e.designation}
                  {e.department && <span className="text-faint"> · {e.department}</span>}
                </Td>
                <Td className="text-muted">{e.joining_date ? formatDate(e.joining_date) : "—"}</Td>
                <Td>
                  <span className="flex items-center gap-3">
                    <EmployeeStatus employee={e} />
                    <StatusNote employee={e} />
                  </span>
                </Td>
              </Tr>
            ))}
        </tbody>
      </Table>
    </div>
  );
}

function StatusNote({ employee: e }: { employee: Employee }) {
  if (e.status === "INVITED" && e.link_expires_at) {
    return <span className="text-[12px] text-faint">until {formatDateTime(e.link_expires_at)}</span>;
  }
  if (e.status === "EXITED" && e.relieving_status === "FAILED") {
    return <span className="text-[12px] text-negative">Relieving letter not sent</span>;
  }
  if (e.last_working_day) {
    const verb = e.status === "EXITED" ? "left" : "last day";
    return (
      <span className="text-[12px] text-faint">
        {verb} {formatDate(e.last_working_day)}
      </span>
    );
  }
  if (e.status === "ACTIVE" && e.welcome_status === "FAILED") {
    return <span className="text-[12px] text-negative">Welcome email not sent</span>;
  }
  return null;
}
