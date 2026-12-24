import type { Metadata } from "next";
import { SectionPage } from "@/components/layout/section-page";
import { BankingView } from "./_components/banking-view";

export const metadata: Metadata = { title: "Banking" };

export default function BankingPage() {
  return (
    <SectionPage id="banking">
      <BankingView />
    </SectionPage>
  );
}
