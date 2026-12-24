import type { Metadata } from "next";
import { Suspense } from "react";
import { Loading } from "@/components/ui/loading";
import { EditAccount } from "../../../_components/edit-account";

export const metadata: Metadata = { title: "Edit account" };

export default function EditAccountPage({ params }: PageProps<"/banking/accounts/[id]/edit">) {
  return (
    <Suspense fallback={<Loading />}>
      {params.then(({ id }) => (
        <EditAccount id={id} />
      ))}
    </Suspense>
  );
}
