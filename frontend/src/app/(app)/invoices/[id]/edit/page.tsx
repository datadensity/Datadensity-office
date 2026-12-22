import type { Metadata } from "next";
import { Suspense } from "react";
import { Loading } from "@/components/ui/loading";
import { EditInvoice } from "../../_components/edit-invoice";

export const metadata: Metadata = { title: "Edit invoice" };

export default function EditInvoicePage({ params }: PageProps<"/invoices/[id]/edit">) {
  return (
    <Suspense fallback={<Loading />}>
      {params.then(({ id }) => (
        <EditInvoice id={id} />
      ))}
    </Suspense>
  );
}
