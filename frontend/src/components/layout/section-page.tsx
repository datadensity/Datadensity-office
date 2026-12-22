import type { ReactNode } from "react";
import { PageHeader } from "@/components/ui/page-header";
import { getSection, type SectionId } from "@/lib/navigation";

interface SectionPageProps {
  id: SectionId;
  actions?: ReactNode;
  children: ReactNode;
}

/** Standard frame for a top-level section: header from the nav config, then content. */
export function SectionPage({ id, actions, children }: SectionPageProps) {
  const section = getSection(id);
  return (
    <div className="flex flex-col gap-10">
      <PageHeader title={section.label} description={section.description} actions={actions} />
      {children}
    </div>
  );
}
