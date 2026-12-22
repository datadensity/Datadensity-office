"use client";

import Link from "next/link";
import { notFound } from "next/navigation";
import { useState, type ReactNode } from "react";
import { AccountingStatus } from "@/components/accounting/accounting-status";
import { RecordApproval } from "@/components/approvals/record-approval";
import { ReceiptPreview } from "@/components/documents/receipt-preview";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { LinesTable } from "@/components/finance/lines-table";
import { StatusBadge } from "@/components/finance/status-badge";
import { useOrganization } from "@/components/session/session-provider";
import { BackLink } from "@/components/ui/back-link";
import { Button, ButtonLink } from "@/components/ui/button";
import { Loading } from "@/components/ui/loading";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { ApiError } from "@/lib/api/client";
import { financeApi, type Expense, type ExpenseAction } from "@/lib/api/finance";
import { canApprove, canManage } from "@/lib/api/organizations";
import { formatDate } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

interface ActionSpec {
  action: ExpenseAction;
  label: string;
  managers?: boolean;
  /** Approving a draft submits and approves it at once: approvers who may approve their own. */
  approver?: boolean;
  variant?: "primary" | "secondary";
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
    { action: "return_to_draft", label: "Return to draft", managers: true, variant: "secondary" },
  ],
};

export function ExpenseDetail({ id }: { id: string }) {
  const org = useOrganization();
  const expense = useResource(() => financeApi.getExpense(org.id, id), `${org.id}:${id}`);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);

  if (expense.error instanceof ApiError && expense.error.status === 404) notFound();
  if (!expense.data) {
    return expense.error ? <ApiErrorAlert error={expense.error} /> : <Loading />;
  }
  const e = expense.data;
  const manager = canManage(org.role);
  const cancelled = e.status === "CANCELLED";

  async function run(write: () => Promise<Expense>) {
    setPending(true);
    setError(null);
    try {
      expense.set(await write());
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  const approveOwn = canApprove(org) && org.self_approval;
  const actions = (ACTIONS[e.status] ?? []).filter(
    (a) => (manager || !a.managers) && (approveOwn || !a.approver),
  );
  const title = e.vendor?.name ?? e.description ?? e.category;

  return (
    <div className="flex flex-col gap-8">
      <BackLink href="/expenses">Expenses</BackLink>
      <PageHeader
        eyebrow={`Expense · ${formatDate(e.expense_date)}`}
        title={title}
        actions={
          <>
            {e.status === "DRAFT" && (
              <ButtonLink href={`/expenses/${e.id}/edit`} variant="secondary">
                Edit
              </ButtonLink>
            )}
            {actions.map((a) => (
              <Button
                key={a.action}
                variant={a.variant ?? "primary"}
                disabled={pending}
                onClick={() =>
                  void run(() => financeApi.expenseAction(org.id, e.id, a.action, e.version))
                }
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
              <Meta label="Vendor">
                {e.vendor ? (
                  <Link
                    href={`/contacts/vendors/${e.vendor.id}`}
                    className="hover:text-accent hover:underline"
                  >
                    {e.vendor.name}
                  </Link>
                ) : (
                  "—"
                )}
              </Meta>
              <Meta label="Category">{e.category}</Meta>
              <Meta label="Bill number">{e.reference ?? "—"}</Meta>
            </div>
            {e.description && <p className="text-[13px] text-muted">{e.description}</p>}
            <LinesTable
              lines={e.lines ?? []}
              currency={e.currency}
              subtotal={e.subtotal}
              taxTotal={e.tax_total}
              total={e.total}
            />
          </div>
        </Panel>

        <div className="flex flex-col gap-6">
          <RecordApproval entityId={e.id} version={e.version} />
          <AccountingStatus entityId={e.id} version={e.version} />
          {e.document_id && <ReceiptPreview documentId={e.document_id} />}
          <Panel title="Status" action={<StatusBadge status={e.status} />}>
            <div className="flex items-center justify-between gap-4 text-[13px]">
              <span className="text-muted">Payment</span>
              <StatusBadge status={e.payment_status} />
            </div>
            {manager && !cancelled && (
              <Button
                variant="secondary"
                className="mt-5 w-full"
                disabled={pending}
                onClick={() =>
                  void run(() =>
                    financeApi.setPaymentStatus(
                      org.id,
                      e.id,
                      e.payment_status === "PAID" ? "UNPAID" : "PAID",
                      e.version,
                    ),
                  )
                }
              >
                {e.payment_status === "PAID" ? "Mark as unpaid" : "Mark as paid"}
              </Button>
            )}
          </Panel>
          {manager && !cancelled && (
            <Button
              variant="danger"
              disabled={pending}
              onClick={() => {
                if (confirm("Cancel this expense? This can't be undone.")) {
                  void run(() => financeApi.expenseAction(org.id, e.id, "cancel", e.version));
                }
              }}
            >
              Cancel expense
            </Button>
          )}
          <p className="text-[12px] leading-relaxed text-faint">
            Version {e.version} · updated {formatDate(e.updated_at)}. Every change is recorded in
            the AuditLog tab of your spreadsheet.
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
