import type { Metadata } from "next";
import { SectionPage } from "@/components/layout/section-page";
import { DashboardView } from "./_components/dashboard-view";

export const metadata: Metadata = { title: "Overview" };

export default function DashboardPage() {
  return (
    <SectionPage id="overview">
      <DashboardView />
    </SectionPage>
  );
}
