import type { Metadata } from "next";
import { SectionPage } from "@/components/layout/section-page";
import { InboxView } from "./_components/inbox-view";

export const metadata: Metadata = { title: "Inbox" };

export default function InboxPage() {
  return (
    <SectionPage id="inbox">
      <InboxView />
    </SectionPage>
  );
}
