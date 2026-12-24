"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { EntryForm, type EntryMode } from "@/components/banking/entry-form";
import { BackLink } from "@/components/ui/back-link";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";

const MODES: readonly EntryMode[] = ["in", "out", "transfer"];

export function NewEntry() {
  const router = useRouter();
  const params = useSearchParams();
  const requested = params.get("mode") as EntryMode | null;
  const mode = requested && MODES.includes(requested) ? requested : "in";
  const account = params.get("account") ?? undefined;
  const back = account ? `/banking/accounts/${account}` : "/banking";
  return (
    <div className="flex flex-col gap-8">
      <BackLink href={back}>{account ? "Account" : "Banking"}</BackLink>
      <PageHeader
        title="New entry"
        description="Payments for invoices and bills are recorded on the invoice or expense itself. Use this for everything else."
      />
      <Panel>
        <EntryForm
          mode={mode}
          accountId={account}
          onSaved={(id) => router.replace(account ? `/banking/accounts/${id}` : "/banking")}
          onCancel={() => router.back()}
        />
      </Panel>
    </div>
  );
}
