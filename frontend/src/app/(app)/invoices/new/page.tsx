import type { Metadata } from "next";
import { Suspense } from "react";
import { Loading } from "@/components/ui/loading";
import { NewInvoice } from "../_components/new-invoice";

export const metadata: Metadata = { title: "New invoice" };

export default function NewInvoicePage() {
  return (
    <Suspense fallback={<Loading />}>
      <NewInvoice />
    </Suspense>
  );
}
