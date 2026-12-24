import type { Metadata } from "next";
import { Suspense } from "react";
import { Loading } from "@/components/ui/loading";
import { AccountDetail } from "../../_components/account-detail";

export const metadata: Metadata = { title: "Account" };

export default function AccountPage({ params }: PageProps<"/banking/accounts/[id]">) {
  return (
    <Suspense fallback={<Loading />}>
      {params.then(({ id }) => (
        <AccountDetail id={id} />
      ))}
    </Suspense>
  );
}
