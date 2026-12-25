import type { Metadata } from "next";
import { SectionPage } from "@/components/layout/section-page";
import { ReimbursementsView } from "./_components/reimbursements-view";

export const metadata: Metadata = { title: "Reimbursements" };

export default function ReimbursementsPage() {
  return (
    <SectionPage id="reimbursements">
      <ReimbursementsView />
    </SectionPage>
  );
}
