import type { Metadata } from "next";
import { SectionPage } from "@/components/layout/section-page";
import { DocumentsView } from "./_components/documents-view";

export const metadata: Metadata = { title: "Documents" };

export default function DocumentsPage() {
  return (
    <SectionPage id="documents">
      <DocumentsView />
    </SectionPage>
  );
}
