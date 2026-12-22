import type { Metadata } from "next";
import { Suspense } from "react";
import { Loading } from "@/components/ui/loading";
import { ContactDetail } from "../../_components/contact-detail";

export const metadata: Metadata = { title: "Contact" };

export default function ContactPage({ params }: PageProps<"/contacts/[kind]/[id]">) {
  return (
    <Suspense fallback={<Loading />}>
      {params.then(({ kind, id }) => (
        <ContactDetail kind={kind} id={id} />
      ))}
    </Suspense>
  );
}
