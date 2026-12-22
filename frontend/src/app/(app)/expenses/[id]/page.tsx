import type { Metadata } from "next";
import { Suspense } from "react";
import { Loading } from "@/components/ui/loading";
import { ExpenseDetail } from "../_components/expense-detail";

export const metadata: Metadata = { title: "Expense" };

export default function ExpensePage({ params }: PageProps<"/expenses/[id]">) {
  return (
    <Suspense fallback={<Loading />}>
      {params.then(({ id }) => (
        <ExpenseDetail id={id} />
      ))}
    </Suspense>
  );
}
