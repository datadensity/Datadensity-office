"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { SourceDocumentNote, useDocumentDraft } from "@/components/documents/document-draft";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { InvoiceForm } from "@/components/finance/invoice-form";
import { BackLink } from "@/components/ui/back-link";
import { Loading } from "@/components/ui/loading";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";

export function NewInvoice() {
  const router = useRouter();
  const params = useSearchParams();
  const documentId = params.get("document");
  const source = useDocumentDraft(documentId, "invoice");

  return (
    <div className="flex flex-col gap-8">
      <BackLink href={documentId ? `/documents/${documentId}` : "/invoices"}>
        {documentId ? "Document" : "Invoices"}
      </BackLink>
      <PageHeader
        title="New invoice"
        description="Saved as a draft. Amounts are calculated exactly on the server, line by line."
      />
      {source.detail && <SourceDocumentNote detail={source.detail} />}
      <ApiErrorAlert error={source.error} />
      <Panel>
        {source.loading ? (
          <Loading />
        ) : (
          <InvoiceForm
            customerId={params.get("customer") ?? undefined}
            fromDocument={source.fromDocument}
            onSaved={(i) => router.replace(`/invoices/${i.id}`)}
            onCancel={() => router.back()}
          />
        )}
      </Panel>
    </div>
  );
}
