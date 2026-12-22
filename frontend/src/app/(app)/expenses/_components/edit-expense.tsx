"use client";

import { notFound, useRouter } from "next/navigation";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { ExpenseForm } from "@/components/finance/expense-form";
import { useOrganization } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { BackLink } from "@/components/ui/back-link";
import { Loading } from "@/components/ui/loading";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { ApiError } from "@/lib/api/client";
import { financeApi } from "@/lib/api/finance";
import { useResource } from "@/lib/use-resource";

export function EditExpense({ id }: { id: string }) {
  const org = useOrganization();
  const router = useRouter();
  const expense = useResource(() => financeApi.getExpense(org.id, id), `${org.id}:${id}`);

  if (expense.error instanceof ApiError && expense.error.status === 404) notFound();
  if (!expense.data) {
    return expense.error ? <ApiErrorAlert error={expense.error} /> : <Loading />;
  }
  const e = expense.data;

  return (
    <div className="flex flex-col gap-8">
      <BackLink href={`/expenses/${id}`}>Expense</BackLink>
      <PageHeader title="Edit expense" />
      {e.status !== "DRAFT" ? (
        <Alert>Only drafts can be edited. Return this expense to draft first.</Alert>
      ) : (
        <Panel>
          <ExpenseForm
            initial={e}
            onSaved={() => router.replace(`/expenses/${id}`)}
            onCancel={() => router.back()}
          />
        </Panel>
      )}
    </div>
  );
}
