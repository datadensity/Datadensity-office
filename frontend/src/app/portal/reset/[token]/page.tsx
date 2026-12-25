import { Suspense } from "react";
import { ResetPin } from "@/components/portal/reset-pin";
import { Loading } from "@/components/ui/loading";

/** Public: the one-time PIN reset link (D-049). The portal layout keeps it unindexed. */
export default function ResetPinPage({ params }: PageProps<"/portal/reset/[token]">) {
  return (
    <Suspense fallback={<Loading />}>
      {params.then(({ token }) => (
        <ResetPin token={token} />
      ))}
    </Suspense>
  );
}
