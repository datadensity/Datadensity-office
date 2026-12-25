import type { Metadata } from "next";
import { Suspense } from "react";
import { Loading } from "@/components/ui/loading";
import { EditEmployee } from "../../_components/edit-employee";

export const metadata: Metadata = { title: "Edit employee" };

export default function EditEmployeePage({ params }: PageProps<"/people/[id]/edit">) {
  return (
    <Suspense fallback={<Loading />}>
      {params.then(({ id }) => (
        <EditEmployee id={id} />
      ))}
    </Suspense>
  );
}
