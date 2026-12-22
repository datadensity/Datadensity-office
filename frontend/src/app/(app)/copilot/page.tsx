import type { Metadata } from "next";
import { SectionPage } from "@/components/layout/section-page";
import { CopilotView } from "./_components/copilot-view";

export const metadata: Metadata = { title: "Copilot" };

export default function CopilotPage() {
  return (
    <SectionPage id="copilot">
      <CopilotView />
    </SectionPage>
  );
}
