"use client";

import { notFound, useRouter } from "next/navigation";
import { AccountForm } from "@/components/banking/account-form";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization } from "@/components/session/session-provider";
import { BackLink } from "@/components/ui/back-link";
import { Loading } from "@/components/ui/loading";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { bankingApi } from "@/lib/api/banking";
import { ApiError } from "@/lib/api/client";
import { useResource } from "@/lib/use-resource";

export function EditAccount({ id }: { id: string }) {
  const org = useOrganization();
  const router = useRouter();
  const account = useResource(() => bankingApi.account(org.id, id), `${org.id}:${id}`);

  if (account.error instanceof ApiError && account.error.status === 404) notFound();
  if (!account.data) {
    return account.error ? <ApiErrorAlert error={account.error} /> : <Loading />;
  }
  return (
    <div className="flex flex-col gap-8">
      <BackLink href={`/banking/accounts/${id}`}>{account.data.name}</BackLink>
      <PageHeader title="Edit account" />
      <Panel>
        <AccountForm
          initial={account.data}
          onSaved={(a) => router.replace(`/banking/accounts/${a.id}`)}
          onCancel={() => router.back()}
        />
      </Panel>
    </div>
  );
}
