import type { Metadata } from "next";
import { SectionPage } from "@/components/layout/section-page";
import { ExpensesView } from "./_components/expenses-view";

export const metadata: Metadata = { title: "Expenses" };

export default function ExpensesPage() {
  return (
    <SectionPage id="expenses">
      <ExpensesView />
    </SectionPage>
  );
}
