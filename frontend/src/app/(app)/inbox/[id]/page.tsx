import type { Metadata } from "next";
import { Suspense } from "react";
import { Loading } from "@/components/ui/loading";
import { MessageDetailView } from "../_components/message-detail";

export const metadata: Metadata = { title: "Message" };

export default function MessagePage({ params }: PageProps<"/inbox/[id]">) {
  return (
    <Suspense fallback={<Loading />}>
      {params.then(({ id }) => (
        <MessageDetailView id={id} />
      ))}
    </Suspense>
  );
}
