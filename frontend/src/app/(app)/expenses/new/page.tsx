import type { Metadata } from "next";
import { Suspense } from "react";
import { Loading } from "@/components/ui/loading";
import { NewExpense } from "../_components/new-expense";

export const metadata: Metadata = { title: "Record expense" };

export default function NewExpensePage() {
  return (
    <Suspense fallback={<Loading />}>
      <NewExpense />
    </Suspense>
  );
}
