import type { Metadata } from "next";
import { Suspense } from "react";
import { Loading } from "@/components/ui/loading";
import { EmployeeDetail } from "../_components/employee-detail";

export const metadata: Metadata = { title: "Employee" };

export default function EmployeePage({ params }: PageProps<"/people/[id]">) {
  return (
    <Suspense fallback={<Loading />}>
      {params.then(({ id }) => (
        <EmployeeDetail id={id} />
      ))}
    </Suspense>
  );
}
