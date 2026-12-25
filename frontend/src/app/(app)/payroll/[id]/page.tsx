import type { Metadata } from "next";
import { Suspense } from "react";
import { Loading } from "@/components/ui/loading";
import { RunDetail } from "../_components/run-detail";

export const metadata: Metadata = { title: "Payroll" };

export default function PayrollRunPage({ params }: PageProps<"/payroll/[id]">) {
  return (
    <Suspense fallback={<Loading />}>
      {params.then(({ id }) => (
        <RunDetail id={id} />
      ))}
    </Suspense>
  );
}
