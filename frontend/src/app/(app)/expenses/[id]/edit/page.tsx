import type { Metadata } from "next";
import { Suspense } from "react";
import { Loading } from "@/components/ui/loading";
import { EditExpense } from "../../_components/edit-expense";

export const metadata: Metadata = { title: "Edit expense" };

export default function EditExpensePage({ params }: PageProps<"/expenses/[id]/edit">) {
  return (
    <Suspense fallback={<Loading />}>
      {params.then(({ id }) => (
        <EditExpense id={id} />
      ))}
    </Suspense>
  );
}
