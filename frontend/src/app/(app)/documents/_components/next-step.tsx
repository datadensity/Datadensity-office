import Link from "next/link";
import { Panel } from "@/components/ui/panel";
import { ButtonLink } from "@/components/ui/button";
import type { DocumentDetail, FinanceDocument, Proposal, Review } from "@/lib/api/documents";
import { readableAmount } from "@/lib/readable";

interface NextStepProps {
  doc: FinanceDocument;
  proposal: Proposal | null;
  review: Review | null;
  linked: DocumentDetail["linked"];
}

const hrefFor = (entity: "expense" | "invoice", id: string) =>
  `/${entity === "expense" ? "expenses" : "invoices"}/${id}`;

/** What to do with this document: the record it suggests, or the one it belongs to. */
export function NextStep({ doc, proposal, review, linked }: NextStepProps) {
  if (linked) {
    return (
      <Panel title="Recorded">
        <p className="text-[13px] text-muted">
          This document is attached to {linked.entity === "expense" ? "expense" : "invoice"}{" "}
          <Link
            href={hrefFor(linked.entity, linked.id)}
            className="text-fg underline underline-offset-4 hover:text-accent"
          >
            {linked.label}
          </Link>
          .
        </p>
      </Panel>
    );
  }
  if (!proposal) {
    if (doc.processing_status !== "NEEDS_REVIEW") return null;
    return (
      <Panel title="Next step">
        <p className="text-[13px] text-muted">
          No record is suggested for this kind of document. Record it by hand, or attach it to an
          existing expense or invoice below.
        </p>
      </Panel>
    );
  }
  const errors = review?.issues.filter((i) => i.severity === "error").length ?? 0;
  const caution =
    errors > 0 ? `${errors} problem${errors === 1 ? "" : "s"} below: fix them in the form.` : null;

  if (proposal.kind === "payment") {
    const { invoice_id, amount } = proposal.values;
    return (
      <Panel title="Next step">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <p className="text-[13px] text-muted">
            A payment of{" "}
            <span className="text-fg">{readableAmount(amount, doc.currency)}</span> for invoice{" "}
            <span className="text-fg">{review?.paid_invoice?.label}</span>. Record it on the
            invoice.
          </p>
          <ButtonLink href={`/invoices/${invoice_id}`}>Open invoice</ButtonLink>
        </div>
      </Panel>
    );
  }

  const expense = proposal.kind === "expense";
  const party = expense ? proposal.values.vendor_name : proposal.values.customer_name;
  const matched = expense ? proposal.values.vendor_id : proposal.values.customer_id;
  const kind = expense ? "vendors" : "customers";

  return (
    <Panel title="Next step">
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <p className="text-[13px] text-muted">
            {expense ? "Record this as an expense" : "Record this as an invoice"}, pre-filled from
            the document. Check every value before saving.
          </p>
          <ButtonLink
            href={`/${expense ? "expenses" : "invoices"}/new?document=${doc.id}`}
          >
            {expense ? "Create expense" : "Create invoice"}
          </ButtonLink>
        </div>
        {party && !matched && (
          <p className="border-l-2 border-accent pl-3 text-[12px] text-muted">
            {party} isn&apos;t one of your {kind} yet.{" "}
            <Link
              href={`/contacts/${kind}/new`}
              className="text-fg underline underline-offset-4 hover:text-accent"
            >
              Add them
            </Link>{" "}
            first{expense ? ", or record the expense without a vendor" : ""}.
          </p>
        )}
        {caution && <p className="text-[12px] text-negative">{caution}</p>}
      </div>
    </Panel>
  );
}
