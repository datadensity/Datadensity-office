import type { Metadata } from "next";
import { SectionPage } from "@/components/layout/section-page";
import { PayrollView } from "./_components/payroll-view";

export const metadata: Metadata = { title: "Payroll" };

export default function PayrollPage() {
  return (
    <SectionPage id="payroll">
      <PayrollView />
    </SectionPage>
  );
}
