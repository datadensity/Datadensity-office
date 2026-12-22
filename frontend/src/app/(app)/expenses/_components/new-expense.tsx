"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { SourceDocumentNote, useDocumentDraft } from "@/components/documents/document-draft";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { ExpenseForm } from "@/components/finance/expense-form";
import { BackLink } from "@/components/ui/back-link";
import { Loading } from "@/components/ui/loading";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";

export function NewExpense() {
  const router = useRouter();
  const params = useSearchParams();
  const documentId = params.get("document");
  const source = useDocumentDraft(documentId, "expense");

  return (
    <div className="flex flex-col gap-8">
      <BackLink href={documentId ? `/documents/${documentId}` : "/expenses"}>
        {documentId ? "Document" : "Expenses"}
      </BackLink>
      <PageHeader
        title="Record expense"
        description="Saved as a draft. You'll be warned if it looks like a bill already recorded."
      />
      {source.detail && <SourceDocumentNote detail={source.detail} />}
      <ApiErrorAlert error={source.error} />
      <Panel>
        {source.loading ? (
          <Loading />
        ) : (
          <ExpenseForm
            vendorId={params.get("vendor") ?? undefined}
            fromDocument={source.fromDocument}
            onSaved={(e) => router.replace(`/expenses/${e.id}`)}
            onCancel={() => router.back()}
          />
        )}
      </Panel>
    </div>
  );
}
