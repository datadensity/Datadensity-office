"use client";

import Link from "next/link";
import { notFound } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";
import { AccountingStatus } from "@/components/accounting/accounting-status";
import { AccountSelect } from "@/components/banking/account-select";
import { PaymentLines } from "@/components/banking/payment-lines";
import { defaultAccountId, useAccounts } from "@/components/banking/use-accounts";
import { RecordApproval } from "@/components/approvals/record-approval";
import { SourceDocumentLink } from "@/components/documents/source-document-link";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { LinesTable } from "@/components/finance/lines-table";
import { Money } from "@/components/finance/money";
import { StatusBadge } from "@/components/finance/status-badge";
import { useOrganization } from "@/components/session/session-provider";
import { BackLink } from "@/components/ui/back-link";
import { Button, ButtonLink, buttonClass } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { Loading } from "@/components/ui/loading";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { ApiError } from "@/lib/api/client";
import { financeApi, type Invoice, type InvoiceAction } from "@/lib/api/finance";
import { canApprove, canManage } from "@/lib/api/organizations";
import { formatDate } from "@/lib/locale";
import { todayIso } from "@/lib/money";
import { useResource } from "@/lib/use-resource";

interface ActionSpec {
  action: InvoiceAction;
  label: string;
  managers?: boolean;
  /** Approving a draft submits and approves it at once: approvers who may approve their own. */
  approver?: boolean;
  variant?: "primary" | "secondary" | "danger";
  confirm?: string;
}

// Mirrors backend/app/finance/lifecycle.py and the approval policy; the server enforces both.
const ACTIONS: Record<string, ActionSpec[]> = {
  DRAFT: [
    { action: "submit", label: "Submit for approval", variant: "secondary" },
    { action: "approve", label: "Approve", approver: true },
  ],
  // Approving a submitted record happens on its approval request (see RecordApproval).
  PENDING_APPROVAL: [
    { action: "return_to_draft", label: "Return to draft", managers: true, variant: "secondary" },
  ],
  APPROVED: [
    { action: "mark_sent", label: "Mark as sent" },
    { action: "return_to_draft", label: "Return to draft", managers: true, variant: "secondary" },
  ],
};
const CANCELLABLE = new Set(["DRAFT", "PENDING_APPROVAL", "APPROVED", "SENT"]);
const PAYABLE = new Set(["APPROVED", "SENT", "PARTIALLY_PAID"]);

export function InvoiceDetail({ id }: { id: string }) {
  const org = useOrganization();
  const invoice = useResource(() => financeApi.getInvoice(org.id, id), `${org.id}:${id}`);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);

  if (invoice.error instanceof ApiError && invoice.error.status === 404) notFound();
  if (!invoice.data) {
    return invoice.error ? <ApiErrorAlert error={invoice.error} /> : <Loading />;
  }
  const inv = invoice.data;
  const manager = canManage(org.role);
  const stored = inv.stored_status;

  async function run(write: () => Promise<Invoice>) {
    setPending(true);
    setError(null);
    try {
      invoice.set(await write());
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  const act = (spec: ActionSpec) => {
    if (spec.confirm && !confirm(spec.confirm)) return;
    void run(() => financeApi.invoiceAction(org.id, inv.id, spec.action, inv.version));
  };

  const approveOwn = canApprove(org) && org.self_approval;
  const actions = (ACTIONS[stored] ?? []).filter(
    (a) => (manager || !a.managers) && (approveOwn || !a.approver),
  );

  return (
    <div className="flex flex-col gap-8">
      <BackLink href="/invoices">Invoices</BackLink>
      <PageHeader
        eyebrow="Invoice"
        title={inv.invoice_number}
        actions={
          <>
            <a
              className={buttonClass("secondary")}
              href={financeApi.invoicePdfUrl(org.id, inv.id)}
              title="Drafts and cancelled invoices are marked as such"
            >
              Download PDF
            </a>
            {stored === "DRAFT" && (
              <ButtonLink href={`/invoices/${inv.id}/edit`} variant="secondary">
                Edit
              </ButtonLink>
            )}
            {actions.map((a) => (
              <Button
                key={a.action}
                variant={a.variant ?? "primary"}
                onClick={() => act(a)}
                disabled={pending}
              >
                {a.label}
              </Button>
            ))}
          </>
        }
      />

      <ApiErrorAlert error={error} />

      <div className="grid gap-6 lg:grid-cols-3">
        <Panel className="lg:col-span-2">
          <div className="flex flex-col gap-8">
            <div className="grid gap-6 text-[13px] sm:grid-cols-3">
              <Meta label="Billed to">
                {inv.customer ? (
                  <Link
                    href={`/contacts/customers/${inv.customer_id}`}
                    className="hover:text-accent hover:underline"
                  >
                    {inv.customer.name}
                  </Link>
                ) : (
                  "Unknown customer"
                )}
              </Meta>
              <Meta label="Issued">{formatDate(inv.issue_date)}</Meta>
              <Meta label="Due">
                <span className={inv.status === "OVERDUE" ? "text-negative" : undefined}>
                  {formatDate(inv.due_date)}
                </span>
              </Meta>
            </div>
            <LinesTable
              lines={inv.lines ?? []}
              currency={inv.currency}
              subtotal={inv.subtotal}
              taxTotal={inv.tax_total}
              total={inv.total}
            />
            {inv.notes && (
              <div className="border-t border-line pt-5 text-[13px]">
                <div className="mb-2 text-[11px] uppercase tracking-[0.16em] text-muted">Notes</div>
                <p className="whitespace-pre-line text-muted">{inv.notes}</p>
              </div>
            )}
            <SourceDocumentLink documentId={inv.document_id} />
          </div>
        </Panel>

        <div className="flex flex-col gap-6">
          <RecordApproval entityId={inv.id} version={inv.version} />
          <AccountingStatus entityId={inv.id} version={inv.version} />
          <Panel title="Status" action={<StatusBadge status={inv.status} />}>
            <dl className="grid grid-cols-[1fr_auto] gap-y-2 text-[13px]">
              <dt className="text-muted">Total</dt>
              <dd className="text-right">
                <Money amount={inv.total} currency={inv.currency} />
              </dd>
              <dt className="text-muted">Paid</dt>
              <dd className="text-right">
                <Money amount={inv.amount_paid} currency={inv.currency} />
              </dd>
              <dt className="border-t border-line pt-2 text-fg">Balance due</dt>
              <dd className="border-t border-line pt-2 text-right font-medium">
                <Money amount={inv.balance_due} currency={inv.currency} />
              </dd>
            </dl>
            {manager && PAYABLE.has(stored) && (
              <PaymentForm key={inv.version} invoice={inv} pending={pending} onSubmit={run} />
            )}
          </Panel>

          {inv.receipts && inv.receipts.length > 0 && (
            <Panel title="Payments received">
              <PaymentLines
                lines={inv.receipts}
                voidEffect="The invoice's balance due goes back up by this amount."
                onChanged={() => void invoice.reload()}
              />
            </Panel>
          )}

          {manager && CANCELLABLE.has(stored) && (
            <Button
              variant="danger"
              onClick={() =>
                act({
                  action: "cancel",
                  label: "Cancel",
                  confirm: `Cancel invoice ${inv.invoice_number}? This can't be undone.`,
                })
              }
              disabled={pending}
            >
              Cancel invoice
            </Button>
          )}
          <p className="text-[12px] leading-relaxed text-faint">
            Version {inv.version} · updated {formatDate(inv.updated_at)}. Every change is recorded
            in the AuditLog tab of your spreadsheet.
          </p>
        </div>
      </div>
    </div>
  );
}

function Meta({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-[11px] uppercase tracking-[0.16em] text-muted">{label}</span>
      <span className="text-fg">{children}</span>
    </div>
  );
}

function PaymentForm({
  invoice,
  pending,
  onSubmit,
}: {
  invoice: Invoice;
  pending: boolean;
  onSubmit: (write: () => Promise<Invoice>) => Promise<void>;
}) {
  const org = useOrganization();
  const accounts = useAccounts();
  const [amount, setAmount] = useState(invoice.balance_due);
  const [account, setAccount] = useState("");
  const [date, setDate] = useState(todayIso());
  const [reference, setReference] = useState("");
  // Banking is optional: with no accounts the payment is recorded on the invoice only.
  const banking = (accounts.data?.length ?? 0) > 0;
  const chosen = account || defaultAccountId(accounts.data, invoice.currency);
  const noAccountInCurrency = banking && !chosen;

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    void onSubmit(() =>
      financeApi.recordPayment(org.id, invoice.id, {
        amount: amount.trim(),
        version: invoice.version,
        account_id: banking ? chosen : undefined,
        payment_date: date,
        reference: reference.trim() || undefined,
      }),
    );
  }

  return (
    <form onSubmit={handleSubmit} className="mt-5 flex flex-col gap-4 border-t border-line pt-5">
      <Field label={`Record payment (${invoice.currency})`} htmlFor="pay">
        <Input
          id="pay"
          inputMode="decimal"
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
          className="text-right tabular-nums"
        />
      </Field>
      {banking && (
        <AccountSelect
          id="pay-account"
          label="Received into"
          accounts={accounts.data}
          value={chosen}
          onChange={setAccount}
          currency={invoice.currency}
        />
      )}
      <div className="grid grid-cols-2 gap-3">
        <Field label="Date" htmlFor="pay-date">
          <Input id="pay-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
        <Field label="Reference" htmlFor="pay-ref">
          <Input
            id="pay-ref"
            value={reference}
            onChange={(e) => setReference(e.target.value)}
            placeholder="UTR / cheque"
            maxLength={50}
          />
        </Field>
      </div>
      <Button
        type="submit"
        disabled={
          pending || !amount.trim() || (!accounts.data && !accounts.error) || noAccountInCurrency
        }
      >
        Record payment
      </Button>
    </form>
  );
}
