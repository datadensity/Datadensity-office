"use client";

import { notFound, useRouter } from "next/navigation";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { InvoiceForm } from "@/components/finance/invoice-form";
import { useOrganization } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { BackLink } from "@/components/ui/back-link";
import { Loading } from "@/components/ui/loading";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { ApiError } from "@/lib/api/client";
import { financeApi } from "@/lib/api/finance";
import { useResource } from "@/lib/use-resource";

export function EditInvoice({ id }: { id: string }) {
  const org = useOrganization();
  const router = useRouter();
  const invoice = useResource(() => financeApi.getInvoice(org.id, id), `${org.id}:${id}`);

  if (invoice.error instanceof ApiError && invoice.error.status === 404) notFound();
  if (!invoice.data) {
    return invoice.error ? <ApiErrorAlert error={invoice.error} /> : <Loading />;
  }
  const inv = invoice.data;

  return (
    <div className="flex flex-col gap-8">
      <BackLink href={`/invoices/${id}`}>{inv.invoice_number}</BackLink>
      <PageHeader title={`Edit ${inv.invoice_number}`} />
      {inv.stored_status !== "DRAFT" ? (
        <Alert>Only drafts can be edited. Return this invoice to draft first.</Alert>
      ) : (
        <Panel>
          <InvoiceForm
            initial={inv}
            onSaved={() => router.replace(`/invoices/${id}`)}
            onCancel={() => router.back()}
          />
        </Panel>
      )}
    </div>
  );
}
