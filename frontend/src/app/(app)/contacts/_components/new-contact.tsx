"use client";

import { notFound, useRouter } from "next/navigation";
import { CONTACT_NOUN, isContactKind } from "@/components/finance/contact-kind";
import { ContactForm } from "@/components/finance/contact-form";
import { BackLink } from "@/components/ui/back-link";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";

export function NewContact({ kind }: { kind: string }) {
  const router = useRouter();
  if (!isContactKind(kind)) notFound();
  const noun = CONTACT_NOUN[kind];

  return (
    <div className="flex flex-col gap-8">
      <BackLink href={`/contacts?type=${kind}`}>{noun.many}</BackLink>
      <PageHeader title={`New ${noun.one.toLowerCase()}`} />
      <Panel>
        <ContactForm
          kind={kind}
          onSaved={(c) => router.replace(`/contacts/${kind}/${c.id}`)}
          onCancel={() => router.back()}
        />
      </Panel>
    </div>
  );
}
