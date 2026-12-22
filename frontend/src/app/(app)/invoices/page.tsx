import type { Metadata } from "next";
import { SectionPage } from "@/components/layout/section-page";
import { InvoicesView } from "./_components/invoices-view";

export const metadata: Metadata = { title: "Invoices" };

export default function InvoicesPage() {
  return (
    <SectionPage id="invoices">
      <InvoicesView />
    </SectionPage>
  );
}
