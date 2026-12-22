import type { Metadata } from "next";
import { Suspense } from "react";
import { Loading } from "@/components/ui/loading";
import { ApprovalDetailView } from "../_components/approval-detail";

export const metadata: Metadata = { title: "Approval" };

export default function ApprovalPage({ params }: PageProps<"/approvals/[id]">) {
  return (
    <Suspense fallback={<Loading />}>
      {params.then(({ id }) => (
        <ApprovalDetailView id={id} />
      ))}
    </Suspense>
  );
}
