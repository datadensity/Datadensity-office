"use client";

import Link from "next/link";
import { notFound } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";
import { AccountSelect } from "@/components/banking/account-select";
import { defaultAccountId, useAccounts } from "@/components/banking/use-accounts";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Money } from "@/components/finance/money";
import { useFinanceReference } from "@/components/finance/use-finance-reference";
import { ClaimStatusBadge } from "@/components/hr/claim-status";
import { useOrganization } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { BackLink } from "@/components/ui/back-link";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { Loading } from "@/components/ui/loading";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { ApiError } from "@/lib/api/client";
import { hrFieldErrors, reimbursementsApi, type Reimbursement } from "@/lib/api/hr";
import { formatDate, formatDateTime } from "@/lib/locale";
import { todayIso } from "@/lib/money";
import { useResource } from "@/lib/use-resource";

export function ReimbursementDetail({ id }: { id: string }) {
  const org = useOrganization();
  const claim = useResource(() => reimbursementsApi.get(org.id, id), `claim:${org.id}:${id}`);

  if (claim.error instanceof ApiError && claim.error.status === 404) notFound();
  if (!claim.data) return claim.error ? <ApiErrorAlert error={claim.error} /> : <Loading />;
  const c = claim.data;
  const receiptUrl = reimbursementsApi.receiptUrl(org.id, c.id);

  return (
    <div className="flex flex-col gap-8">
      <BackLink href="/reimbursements">Reimbursements</BackLink>
      <PageHeader
        eyebrow={`${c.claim_number} · ${c.employee_code}`}
        title={c.employee_name}
        description={`${c.category} · ${formatDate(c.expense_date)}`}
        actions={<ClaimStatusBadge status={c.status} />}
      />

      <div className="grid items-start gap-6 lg:grid-cols-3">
        <div className="flex flex-col gap-6 lg:col-span-2">
          <Panel title="Claim">
            <div className="flex flex-col gap-6">
              <div className="flex flex-col gap-1">
                <span className="text-[11px] uppercase tracking-[0.16em] text-muted">Amount</span>
                <Money amount={c.amount} currency={c.currency} className="text-3xl text-fg" />
              </div>
              <dl className="flex flex-col gap-3 text-[13px]">
                <Row label="What for">{c.description}</Row>
                <Row label="Spent on">{formatDate(c.expense_date)}</Row>
                <Row label="Category">{c.category}</Row>
                <Row label="Booked as">{c.expense_category}</Row>
                <Row label="Submitted">{formatDateTime(c.submitted_at)}</Row>
              </dl>
            </div>
          </Panel>
          <Panel
            title="Receipt"
            action={
              c.has_receipt && (
                <a
                  href={receiptUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="text-[12px] text-accent hover:underline"
                >
                  Open
                </a>
              )
            }
          >
            {c.has_receipt ? (
              <iframe src={receiptUrl} title="Receipt" className="h-[60vh] w-full bg-ink" />
            ) : (
              <Alert>
                No receipt. The employee&rsquo;s reason:{" "}
                <span className="text-fg">{c.no_receipt_reason}</span>
              </Alert>
            )}
          </Panel>
        </div>

        <div className="flex flex-col gap-6">
          <Decision claim={c} onChanged={claim.set} />
        </div>
      </div>
    </div>
  );
}

function Decision({
  claim: c,
  onChanged,
}: {
  claim: Reimbursement;
  onChanged: (c: Reimbursement) => void;
}) {
  if (c.status === "SUBMITTED") return <Decide claim={c} onChanged={onChanged} />;
  return (
    <>
      <Panel title="Decision">
        <dl className="flex flex-col gap-3 text-[13px]">
          {c.status === "WITHDRAWN" ? (
            <p className="text-muted">The employee withdrew this claim.</p>
          ) : (
            <>
              <Row label={c.status === "REJECTED" ? "Rejected" : "Approved"}>
                {c.decided_at && formatDateTime(c.decided_at)}
              </Row>
              <Row label="By">{c.decided_by}</Row>
              <Row label={c.status === "REJECTED" ? "Reason" : "Note"}>{c.decision_note}</Row>
            </>
          )}
          {c.expense_id && (
            <Row label="Expense">
              <Link href={`/expenses/${c.expense_id}`} className="text-accent hover:underline">
                Open in Expenses
              </Link>
            </Row>
          )}
        </dl>
      </Panel>
      {c.status === "APPROVED" && <Pay claim={c} onChanged={onChanged} />}
      {c.status === "PAID" && (
        <Panel title="Payment">
          <dl className="flex flex-col gap-3 text-[13px]">
            <Row label="Paid">{c.paid_at && formatDateTime(c.paid_at)}</Row>
            <Row label="Reference">{c.payment_reference}</Row>
          </dl>
        </Panel>
      )}
    </>
  );
}

function Decide({
  claim: c,
  onChanged,
}: {
  claim: Reimbursement;
  onChanged: (c: Reimbursement) => void;
}) {
  const org = useOrganization();
  const reference = useFinanceReference();
  const [category, setCategory] = useState(c.expense_category);
  const [note, setNote] = useState("");
  const [rejecting, setRejecting] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const errors = hrFieldErrors(error);

  async function run(write: () => Promise<Reimbursement>) {
    setPending(true);
    setError(null);
    try {
      onChanged(await write());
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  function approve(e: FormEvent) {
    e.preventDefault();
    void run(() =>
      reimbursementsApi.approve(org.id, c.id, {
        version: c.version,
        note: note.trim() || undefined,
        expense_category: category,
      }),
    );
  }

  function reject() {
    void run(() => reimbursementsApi.reject(org.id, c.id, { version: c.version, note: note.trim() }));
  }

  return (
    <Panel title="Decide">
      <form onSubmit={approve} className="flex flex-col gap-5">
        <ApiErrorAlert error={error} />
        {!rejecting && (
          <Field
            label="Book as"
            htmlFor="c-category"
            hint="The expense category in your books"
            error={errors.expense_category}
          >
            <Select id="c-category" value={category} onChange={(e) => setCategory(e.target.value)}>
              {!reference && <option value={category}>{category}</option>}
              {reference?.expense_categories.map((x) => (
                <option key={x} value={x}>
                  {x}
                </option>
              ))}
            </Select>
          </Field>
        )}
        <Field
          label={rejecting ? "Reason (the employee sees it)" : "Note"}
          htmlFor="c-note"
          hint={rejecting ? undefined : "Optional. The employee sees it."}
          error={errors.note}
        >
          <Textarea
            id="c-note"
            rows={3}
            maxLength={2000}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            autoFocus={rejecting}
          />
        </Field>
        {rejecting ? (
          <div className="flex gap-3">
            <Button variant="danger" disabled={pending || note.trim().length < 3} onClick={reject}>
              Reject claim
            </Button>
            <Button variant="ghost" onClick={() => setRejecting(false)}>
              Back
            </Button>
          </div>
        ) : (
          <div className="flex flex-col gap-3">
            <Button type="submit" disabled={pending}>
              {pending ? "Saving…" : "Approve"}
            </Button>
            <Button variant="ghost" onClick={() => setRejecting(true)}>
              Reject…
            </Button>
            <p className="text-[12px] leading-relaxed text-faint">
              Approving adds it to Expenses as an approved expense, ready to pay. The employee gets
              an email either way.
            </p>
          </div>
        )}
      </form>
    </Panel>
  );
}

function Pay({ claim: c, onChanged }: { claim: Reimbursement; onChanged: (c: Reimbursement) => void }) {
  const org = useOrganization();
  const accounts = useAccounts();
  const [account, setAccount] = useState("");
  const [date, setDate] = useState(todayIso());
  const [reference, setReference] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  // Banking is optional: with no accounts the claim is just marked paid.
  const banking = (accounts.data?.length ?? 0) > 0;
  const chosen = account || defaultAccountId(accounts.data, c.currency);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      onChanged(
        await reimbursementsApi.pay(org.id, c.id, {
          version: c.version,
          account_id: banking ? chosen : undefined,
          payment_date: date,
          reference: reference.trim() || undefined,
        }),
      );
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  return (
    <Panel title="Pay">
      <form onSubmit={submit} className="flex flex-col gap-4">
        <ApiErrorAlert error={error} />
        <p className="text-[13px] text-muted">
          Transfer <Money amount={c.amount} currency={c.currency} className="text-fg" /> to{" "}
          {c.employee_name}, then record it here.
        </p>
        {banking && (
          <AccountSelect
            id="claim-paid-from"
            label="Paid from"
            accounts={accounts.data}
            value={chosen}
            onChange={setAccount}
            currency={c.currency}
          />
        )}
        <div className="grid grid-cols-2 gap-3">
          <Field label="Date" htmlFor="claim-date">
            <Input
              id="claim-date"
              type="date"
              value={date}
              max={todayIso()}
              onChange={(e) => setDate(e.target.value)}
            />
          </Field>
          <Field label="Reference" htmlFor="claim-ref" hint="UTR or cheque no.">
            <Input
              id="claim-ref"
              value={reference}
              maxLength={50}
              onChange={(e) => setReference(e.target.value)}
            />
          </Field>
        </div>
        <Button type="submit" disabled={pending}>
          {pending ? "Saving…" : "Mark as paid"}
        </Button>
      </form>
    </Panel>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[6.5rem_1fr] gap-3">
      <dt className="text-faint">{label}</dt>
      <dd className="whitespace-pre-line break-words text-fg">{children || "—"}</dd>
    </div>
  );
}
