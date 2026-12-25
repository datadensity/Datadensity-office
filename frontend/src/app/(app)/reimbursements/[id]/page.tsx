import type { Metadata } from "next";
import { Suspense } from "react";
import { Loading } from "@/components/ui/loading";
import { ReimbursementDetail } from "../_components/reimbursement-detail";

export const metadata: Metadata = { title: "Claim" };

export default function ReimbursementPage({ params }: PageProps<"/reimbursements/[id]">) {
  return (
    <Suspense fallback={<Loading />}>
      {params.then(({ id }) => (
        <ReimbursementDetail id={id} />
      ))}
    </Suspense>
  );
}
