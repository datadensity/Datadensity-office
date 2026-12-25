import type { Metadata } from "next";
import { SectionPage } from "@/components/layout/section-page";
import { PeopleView } from "./_components/people-view";

export const metadata: Metadata = { title: "People" };

export default function PeoplePage() {
  return (
    <SectionPage id="people">
      <PeopleView />
    </SectionPage>
  );
}
