"use client";

import { useRouter } from "next/navigation";
import { AccountForm } from "@/components/banking/account-form";
import { BackLink } from "@/components/ui/back-link";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";

export function NewAccount() {
  const router = useRouter();
  return (
    <div className="flex flex-col gap-8">
      <BackLink href="/banking">Banking</BackLink>
      <PageHeader
        title="Add account"
        description="A bank account, cash, a credit card or a wallet. Your first account becomes the default: payments go there unless you choose another."
      />
      <Panel>
        <AccountForm
          onSaved={(a) => router.replace(`/banking/accounts/${a.id}`)}
          onCancel={() => router.back()}
        />
      </Panel>
    </div>
  );
}
