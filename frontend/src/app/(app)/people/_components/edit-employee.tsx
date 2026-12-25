"use client";

import { notFound, useRouter } from "next/navigation";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { EmployeeForm } from "@/components/hr/employee-form";
import { useOrganization } from "@/components/session/session-provider";
import { BackLink } from "@/components/ui/back-link";
import { Loading } from "@/components/ui/loading";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { ApiError } from "@/lib/api/client";
import { hrApi } from "@/lib/api/hr";
import { useResource } from "@/lib/use-resource";

export function EditEmployee({ id }: { id: string }) {
  const org = useOrganization();
  const router = useRouter();
  const employee = useResource(() => hrApi.employee(org.id, id), `${org.id}:${id}`);

  if (employee.error instanceof ApiError && employee.error.status === 404) notFound();
  if (!employee.data) {
    return employee.error ? <ApiErrorAlert error={employee.error} /> : <Loading />;
  }
  const e = employee.data;
  return (
    <div className="flex flex-col gap-8">
      <BackLink href={`/people/${id}`}>{e.name}</BackLink>
      <PageHeader eyebrow={e.employee_code} title="Edit employee" />
      <Panel>
        <EmployeeForm
          employee={e}
          onSaved={() => router.replace(`/people/${id}`)}
          onCancel={() => router.back()}
        />
      </Panel>
    </div>
  );
}
