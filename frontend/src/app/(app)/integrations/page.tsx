import type { Metadata } from "next";
import { Suspense } from "react";
import { SectionPage } from "@/components/layout/section-page";
import { Loading } from "@/components/ui/loading";
import { IntegrationsView } from "./_components/integrations-view";

export const metadata: Metadata = { title: "Integrations" };

export default function IntegrationsPage() {
  return (
    <SectionPage id="integrations">
      <Suspense fallback={<Loading />}>
        <IntegrationsView />
      </Suspense>
    </SectionPage>
  );
}
