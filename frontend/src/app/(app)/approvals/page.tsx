import type { Metadata } from "next";
import { SectionPage } from "@/components/layout/section-page";
import { ApprovalsView } from "./_components/approvals-view";

export const metadata: Metadata = { title: "Approvals" };

export default function ApprovalsPage() {
  return (
    <SectionPage id="approvals">
      <ApprovalsView />
    </SectionPage>
  );
}
