"use client";

import Link from "next/link";
import { notFound, useRouter } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";
import { ApprovalStatusBadge, approvalStatusLabel } from "@/components/approvals/approval-status";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { LinesTable } from "@/components/finance/lines-table";
import { Money } from "@/components/finance/money";
import { StatusBadge } from "@/components/finance/status-badge";
import { useOrganization } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { BackLink } from "@/components/ui/back-link";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Textarea } from "@/components/ui/field";
import { Loading } from "@/components/ui/loading";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import {
  actorName,
  approvalsApi,
  recordHref,
  type ApprovalDetail,
  type ApprovalSource,
} from "@/lib/api/approvals";
import { ApiError } from "@/lib/api/client";
import { formatDate, formatDateTime } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

const OPEN = new Set(["RECEIVED", "PROCESSING", "PROPOSED", "PENDING_APPROVAL"]);

export function ApprovalDetailView({ id }: { id: string }) {
  const org = useOrganization();
  const router = useRouter();
  const approval = useResource(() => approvalsApi.get(org.id, id), `${org.id}:${id}`);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const [rejecting, setRejecting] = useState(false);

  if (approval.error instanceof ApiError && approval.error.status === 404) notFound();
  if (!approval.data) {
    return approval.error ? <ApiErrorAlert error={approval.error} /> : <Loading />;
  }
  const a = approval.data;
  const open = OPEN.has(a.status);
  const noun = a.entity;

  async function run(write: () => Promise<ApprovalDetail>): Promise<boolean> {
    setPending(true);
    setError(null);
    try {
      approval.set(await write());
      return true;
    } catch (err) {
      setError(err);
      // A refused decision may have changed the request (e.g. marked outdated).
      if (err instanceof ApiError && err.status === 409) await approval.reload();
      return false;
    } finally {
      setPending(false);
    }
  }

  const edit = async () => {
    const ok = await run(() => approvalsApi.withdraw(org.id, a.id, a.version, "Withdrawn to edit"));
    if (ok) router.push(`${recordHref(a)}/edit`);
  };

  return (
    <div className="flex flex-col gap-8">
      <BackLink href="/approvals">Approvals</BackLink>
      <PageHeader
        eyebrow={`Approval request · ${noun}`}
        title={a.summary}
        actions={
          <>
            {open && a.allowed.withdraw && (
              <Button variant="secondary" disabled={pending} onClick={() => void edit()}>
                Edit
              </Button>
            )}
            {open && a.allowed.reject && (
              <Button
                variant="secondary"
                disabled={pending || rejecting}
                onClick={() => setRejecting(true)}
              >
                Reject
              </Button>
            )}
            {open && a.allowed.approve && (
              <Button
                disabled={pending || a.changed}
                onClick={() => void run(() => approvalsApi.approve(org.id, a.id, a.version))}
              >
                Approve
              </Button>
            )}
            {a.allowed.retry && (
              <Button
                disabled={pending}
                onClick={() => void run(() => approvalsApi.retry(org.id, a.id, a.version))}
              >
                Retry now
              </Button>
            )}
          </>
        }
      />

      <ApiErrorAlert error={error} />
      <StateNotice approval={a} />

      {rejecting && (
        <RejectForm
          pending={pending}
          onCancel={() => setRejecting(false)}
          onReject={async (reason) => {
            if (await run(() => approvalsApi.reject(org.id, a.id, a.version, reason))) {
              setRejecting(false);
            }
          }}
        />
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="flex flex-col gap-6 lg:col-span-2">
          <Operation approval={a} />
          <Details approval={a} />
          <Source source={a.document} source_kind={a.source} />
        </div>
        <div className="flex flex-col gap-6">
          <Checks approval={a} />
          <RequestFacts approval={a} />
          <History approval={a} />
        </div>
      </div>
    </div>
  );
}

// --- Notices --------------------------------------------------------------------------

function StateNotice({ approval: a }: { approval: ApprovalDetail }) {
  const open = OPEN.has(a.status);
  if (open && a.changed) {
    return (
      <Alert tone="negative">
        This {a.entity} no longer matches what was submitted, so it can&apos;t be approved. Ask for
        it to be submitted again.
      </Alert>
    );
  }
  if (open && a.allowed.reason) return <Alert>{a.allowed.reason}</Alert>;
  if (a.status === "EXECUTION_FAILED" || a.status === "EXECUTING" || a.status === "APPROVED") {
    return (
      <Alert tone="negative">
        Approved, but not applied to the {a.entity} yet
        {a.execution_error ? `: ${a.execution_error}` : "."} Datadensity office retries automatically;
        approvers can retry now.
      </Alert>
    );
  }
  if (a.status === "COMPLETED" && a.changed) {
    return (
      <Alert tone="negative">
        The {a.entity} changed after it was approved (for example, edited in the spreadsheet). This
        approval describes the earlier version.
      </Alert>
    );
  }
  if (a.status === "COMPLETED") {
    return <Alert tone="positive">Approved and applied to the {a.entity}.</Alert>;
  }
  if (a.reason) {
    return (
      <Alert>
        {approvalStatusLabel(a.status)}: {a.reason}
      </Alert>
    );
  }
  return null;
}

function RejectForm({
  pending,
  onCancel,
  onReject,
}: {
  pending: boolean;
  onCancel: () => void;
  onReject: (reason: string) => Promise<void>;
}) {
  const [reason, setReason] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (reason.trim()) void onReject(reason.trim());
  };
  return (
    <Panel title="Reject">
      <form onSubmit={submit} className="flex flex-col gap-4">
        <Field
          label="Reason"
          htmlFor="reject-reason"
          hint="The submitter sees this. The record returns to draft so it can be corrected."
        >
          <Textarea
            id="reject-reason"
            required
            maxLength={500}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            autoFocus
          />
        </Field>
        <div className="flex gap-3">
          <Button type="submit" variant="danger" disabled={pending || !reason.trim()}>
            Reject
          </Button>
          <Button variant="ghost" onClick={onCancel} disabled={pending}>
            Cancel
          </Button>
        </div>
      </form>
    </Panel>
  );
}

// --- Main column ------------------------------------------------------------------------

function Operation({ approval: a }: { approval: ApprovalDetail }) {
  const amount =
    a.total && a.currency ? <Money amount={a.total} currency={a.currency} /> : "an unknown amount";
  const effect =
    a.entity === "invoice"
      ? "Once approved, the invoice can be sent and take payments."
      : "Once approved, the expense counts in your books.";
  const p = a.payload;
  const name = String(
    (a.entity === "invoice" ? p.invoice_number : p.reference || p.category) ?? "",
  );
  return (
    <Panel title="Proposed operation">
      <p className="text-[15px] leading-relaxed text-fg">
        Approve {a.entity} <span className="text-accent">{name}</span>{" "}
        {a.entity === "invoice" ? "to" : "from"} {a.counterparty ?? "—"} for {amount}.
      </p>
      <p className="mt-2 text-[13px] text-muted">{effect}</p>
    </Panel>
  );
}

function Details({ approval: a }: { approval: ApprovalDetail }) {
  const record = a.invoice ?? a.expense;
  if (!record) {
    return (
      <Panel title="Transaction details">
        <Alert tone="negative">The {a.entity} can&apos;t be read right now.</Alert>
      </Panel>
    );
  }
  return (
    <Panel
      title="Transaction details"
      action={
        <Link
          href={recordHref(a)}
          className="text-[12px] text-muted underline-offset-4 hover:text-accent hover:underline"
        >
          Open {a.entity}
        </Link>
      }
    >
      <div className="flex flex-col gap-8">
        <div className="grid gap-6 text-[13px] sm:grid-cols-3">
          {a.invoice ? (
            <>
              <Meta label="Customer">{a.invoice.customer?.name ?? "—"}</Meta>
              <Meta label="Issued">{formatDate(a.invoice.issue_date)}</Meta>
              <Meta label="Due">{formatDate(a.invoice.due_date)}</Meta>
            </>
          ) : a.expense ? (
            <>
              <Meta label="Vendor">{a.expense.vendor?.name ?? "—"}</Meta>
              <Meta label="Date">{formatDate(a.expense.expense_date)}</Meta>
              <Meta label="Category">{a.expense.category}</Meta>
              <Meta label="Bill number">{a.expense.reference ?? "—"}</Meta>
              <Meta label="Payment">
                <StatusBadge status={a.expense.payment_status} />
              </Meta>
            </>
          ) : null}
          <Meta label="Record status">
            <StatusBadge status={record.status} />
          </Meta>
        </div>
        {(a.invoice?.notes || a.expense?.description) && (
          <p className="text-[13px] text-muted">{a.invoice?.notes ?? a.expense?.description}</p>
        )}
        <LinesTable
          lines={record.lines ?? []}
          currency={record.currency}
          subtotal={record.subtotal}
          taxTotal={record.tax_total}
          total={record.total}
        />
      </div>
    </Panel>
  );
}

const CONFIDENCE: Record<
  ApprovalSource["confidence"],
  [string, "positive" | "accent" | "negative", string]
> = {
  high: ["High", "positive", "Read from the document; nothing flagged, and the record matches it."],
  medium: [
    "Medium",
    "accent",
    "The AI was unsure about some fields. Check them against the document.",
  ],
  low: ["Low", "negative", "The record differs from what the document says."],
};

function Source({
  source,
  source_kind,
}: {
  source: ApprovalSource | null;
  source_kind: string | null;
}) {
  if (!source) {
    return (
      <Panel title="Source">
        <p className="text-[13px] text-muted">
          {source_kind === "document"
            ? "Created from a document."
            : "Entered by a person; no source document."}
        </p>
      </Panel>
    );
  }
  const [label, tone, meaning] = CONFIDENCE[source.confidence];
  return (
    <Panel title="Source" action={<Badge tone={tone}>Confidence · {label}</Badge>}>
      <div className="flex flex-col gap-5 text-[13px]">
        <div className="flex flex-col gap-1.5">
          <Link
            href={`/documents/${source.document_id}`}
            className="text-fg underline underline-offset-4 hover:text-accent"
          >
            {source.file_name}
          </Link>
          {source.summary && <p className="text-muted">{source.summary}</p>}
        </div>
        <p className="text-muted">{meaning}</p>
        {source.uncertain_fields.length > 0 && (
          <Meta label="The AI was unsure about">
            {source.uncertain_fields.map((f) => f.replaceAll("_", " ")).join(", ")}
          </Meta>
        )}
        {source.differences.length > 0 && <Marks items={source.differences} tone="negative" />}
      </div>
    </Panel>
  );
}

// --- Side column ------------------------------------------------------------------------

function Checks({ approval: a }: { approval: ApprovalDetail }) {
  const warnings = a.checks.filter((c) => c.level === "warning").map((c) => c.message);
  const notes = a.checks.filter((c) => c.level === "note").map((c) => c.message);
  return (
    <Panel title="Checks">
      <div className="flex flex-col gap-5">
        {warnings.length === 0 && notes.length === 0 ? (
          <p className="text-[13px] text-muted">No issues found.</p>
        ) : (
          <>
            <Marks items={warnings} tone="accent" />
            <Marks items={notes} tone="muted" />
          </>
        )}
        {a.missing.length > 0 && (
          <div className="flex flex-col gap-3 border-t border-line pt-4">
            <span className="text-[11px] uppercase tracking-[0.16em] text-muted">Missing</span>
            <Marks items={a.missing} tone="muted" />
          </div>
        )}
      </div>
    </Panel>
  );
}

function RequestFacts({ approval: a }: { approval: ApprovalDetail }) {
  return (
    <Panel title="Request" action={<ApprovalStatusBadge status={a.status} />}>
      <dl className="flex flex-col gap-3 text-[13px]">
        <Fact label="Submitted by">{actorName(a.proposed_by)}</Fact>
        <Fact label="Submitted">{formatDateTime(a.submitted_at)}</Fact>
        <Fact label="Reviewed version">v{a.entity_version}</Fact>
        {a.decided_by && <Fact label="Decided by">{actorName(a.decided_by)}</Fact>}
        {a.decided_at && <Fact label="Decided">{formatDateTime(a.decided_at)}</Fact>}
        {a.executed_at && <Fact label="Applied">{formatDateTime(a.executed_at)}</Fact>}
        {a.attempts > 1 && <Fact label="Attempts">{a.attempts}</Fact>}
      </dl>
    </Panel>
  );
}

function History({ approval: a }: { approval: ApprovalDetail }) {
  return (
    <Panel title="History">
      <ol className="flex flex-col">
        {[...a.history].reverse().map((h, i) => (
          <li key={i} className="flex gap-3 border-l border-line pb-4 pl-4 last:pb-0">
            <div className="flex min-w-0 flex-col gap-1 text-[13px]">
              <span className="text-fg">{approvalStatusLabel(h.status)}</span>
              <span className="text-[11px] text-faint">
                {actorName(h.actor)} · {formatDateTime(h.at)}
              </span>
              {h.note && <span className="text-muted">{h.note}</span>}
            </div>
          </li>
        ))}
      </ol>
      <p className="mt-4 text-[11px] leading-relaxed text-faint">
        Every step is also written to the AuditLog tab of your spreadsheet.
      </p>
    </Panel>
  );
}

// --- Bits ------------------------------------------------------------------------------

const MARK_TONES = { accent: "text-accent", negative: "text-negative", muted: "text-faint" };

function Marks({ items, tone }: { items: string[]; tone: keyof typeof MARK_TONES }) {
  if (items.length === 0) return null;
  return (
    <ul className="flex flex-col gap-2 text-[13px]">
      {items.map((m) => (
        <li key={m} className="flex gap-3">
          <span className={`${MARK_TONES[tone]} text-[9px] leading-5`} aria-hidden>
            ■
          </span>
          <span className="text-fg">{m}</span>
        </li>
      ))}
    </ul>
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

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4">
      <dt className="text-muted">{label}</dt>
      <dd className="text-right text-fg">{children}</dd>
    </div>
  );
}
