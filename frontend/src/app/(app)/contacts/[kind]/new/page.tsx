import type { Metadata } from "next";
import { Suspense } from "react";
import { Loading } from "@/components/ui/loading";
import { NewContact } from "../../_components/new-contact";

export const metadata: Metadata = { title: "New contact" };

export default function NewContactPage({ params }: PageProps<"/contacts/[kind]/new">) {
  return (
    <Suspense fallback={<Loading />}>
      {params.then(({ kind }) => (
        <NewContact kind={kind} />
      ))}
    </Suspense>
  );
}
