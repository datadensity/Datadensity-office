import type { Metadata } from "next";
import { Suspense } from "react";
import { SectionPage } from "@/components/layout/section-page";
import { Loading } from "@/components/ui/loading";
import { ContactsView } from "./_components/contacts-view";

export const metadata: Metadata = { title: "Contacts" };

export default function ContactsPage() {
  return (
    <SectionPage id="contacts">
      <Suspense fallback={<Loading />}>
        <ContactsView />
      </Suspense>
    </SectionPage>
  );
}
