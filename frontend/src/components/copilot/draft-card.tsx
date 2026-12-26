"use client";

import Link from "next/link";
import { useState } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { CONTACT_NOUN } from "@/components/finance/contact-kind";
import { DuplicateWarning, isPossibleDuplicate } from "@/components/finance/duplicate-warning";
import { StatusBadge } from "@/components/finance/status-badge";
import { useOrganization } from "@/components/session/session-provider";
import { Button } from "@/components/ui/button";
import type { RecordEntity } from "@/lib/api/channels";
import type { Draft, SavedDraft } from "@/lib/api/copilot";
import { financeApi, type ContactKind, type LineInput } from "@/lib/api/finance";
import { formatDate } from "@/lib/locale";
import { formatMoney } from "@/lib/money";

/** The API takes absent optional fields; drafts spell them as null. */
function compact<T extends object>(values: T): { [K in keyof T]: Exclude<T[K], null> } {
  return Object.fromEntries(Object.entries(values).filter(([, v]) => v !== null)) as never;
}

const CONTACT_KIND: Record<"customer" | "vendor", ContactKind> = {
  customer: "customers",
  vendor: "vendors",
};

type Saved = SavedDraft;

function Facts({ items }: { items: [string, React.ReactNode][] }) {
  return (
    <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
      {items.map(([label, value]) => (
        <div key={label} className="flex flex-col gap-1">
          <dt className="text-[10px] uppercase tracking-[0.16em] text-faint">{label}</dt>
          <dd className="text-[13px] text-fg">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Lines({ lines, currency }: { lines: LineInput[]; currency: string }) {
  return (
    <ul className="divide-y divide-line border-y border-line text-[13px]">
      {lines.map((line, i) => (
        <li key={i} className="flex items-baseline justify-between gap-4 py-2">
          <span className="text-fg">{line.description}</span>
          <span className="shrink-0 tabular-nums text-muted">
            {line.quantity} × {formatMoney(line.unit_price, currency)}
            {line.tax_rate && line.tax_rate !== "0" ? ` + ${line.tax_rate}%` : ""}
          </span>
        </li>
      ))}
    </ul>
  );
}

function facts(draft: Draft): [string, React.ReactNode][] {
  const date = (v: string | null, empty = "—") => (v ? formatDate(v) : empty);
  switch (draft.kind) {
    case "invoice":
      return [
        [
          "Customer",
          draft.new_contact
            ? `${draft.new_contact.name} (new)`
            : draft.title.replace(/^Draft invoice for /, ""),
        ],
        ["Issued", date(draft.values.issue_date)],
        ["Due", date(draft.values.due_date, "Customer terms")],
        ["Number", draft.values.invoice_number ?? "Next in sequence"],
      ];
    case "invoice_update":
      return [
        ["Due", date(draft.values.due_date)],
        ["Notes", draft.values.notes ?? "—"],
      ];
    case "expense":
      return [
        [
          "Vendor",
          draft.new_contact
            ? `${draft.new_contact.name} (new)`
            : draft.values.vendor_id
              ? draft.title.replace(/^Draft expense from /, "")
              : "—",
        ],
        ["Date", date(draft.values.expense_date)],
        ["Category", draft.values.category],
        ["Payment", <StatusBadge key="p" status={draft.values.payment_status} />],
      ];
    case "payment":
      return [
        ["Received", date(draft.values.payment_date)],
        ["Reference", draft.values.reference ?? "—"],
      ];
    default:
      return [
        ["Name", draft.values.name || "—"],
        ["Email", draft.values.email ?? "—"],
        ["Tax ID", draft.values.tax_id ?? "—"],
        [
          "Terms",
          draft.values.payment_terms_days != null ? `${draft.values.payment_terms_days} days` : "—",
        ],
      ];
  }
}

interface DraftCardProps {
  draft: Draft;
  /** Told what the draft became once it is saved (the Inbox marks its message done). */
  onSaved?: (record: { entity: RecordEntity; id: string }) => void;
  /** What the draft became when it was shown before (a reopened copilot chat). */
  saved?: SavedDraft | null;
  /** Told what the draft became, and when it is submitted, to keep it with the chat. */
  onRemember?: (saved: SavedDraft) => void;
}

/** A proposed record. Saving it goes through the normal finance API, as a person. */
export function DraftCard({ draft, onSaved, saved: before, onRemember }: DraftCardProps) {
  const org = useOrganization();
  const [keys] = useState(() => ({
    contact: crypto.randomUUID(),
    record: crypto.randomUUID(),
  }));
  const [contactId, setContactId] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  /** Where the records a duplicate warning lists live (it depends on which call refused). */
  const [duplicatesAt, setDuplicatesAt] = useState("");
  const [saved, setSavedState] = useState<Saved | null>(before ?? null);
  const [submitted, setSubmitted] = useState(Boolean(before?.submitted));
  const setSaved = (next: Saved) => {
    setSavedState(next);
    onRemember?.(next);
  };

  async function submitForApproval(target: NonNullable<Saved["submit"]>) {
    setPending(true);
    setError(null);
    try {
      if (target.entity === "invoice") {
        await financeApi.invoiceAction(org.id, target.id, "submit", target.version);
      } else {
        await financeApi.expenseAction(org.id, target.id, "submit", target.version);
      }
      setSubmitted(true);
      if (saved) onRemember?.({ ...saved, submitted: true });
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  async function confirm(allowDuplicate = false) {
    setPending(true);
    setError(null);
    let step = "";
    try {
      // A new customer or vendor first, once: a retry reuses it.
      let newContactId = contactId;
      if (draft.new_contact && !newContactId) {
        step = `/contacts/${draft.new_contact.kind}`;
        const contact = await financeApi.createContact(
          org.id,
          draft.new_contact.kind,
          { name: draft.new_contact.name },
          { key: keys.contact, allowDuplicate },
        );
        newContactId = contact.id;
        setContactId(contact.id);
      }
      step =
        draft.kind === "expense"
          ? "/expenses"
          : draft.kind === "payment"
            ? "/invoices"
            : `/contacts/${draft.kind}s`;
      switch (draft.kind) {
        case "invoice": {
          const values = compact(draft.values);
          delete values.version; // updates only
          const invoice = await financeApi.createInvoice(
            org.id,
            {
              ...values,
              customer_id: newContactId ?? draft.values.customer_id ?? "",
            },
            keys.record,
          );
          setSaved({
            href: `/invoices/${invoice.id}`,
            label: `Open ${invoice.invoice_number}`,
            message: "Saved as a draft invoice.",
            submit: { entity: "invoice", id: invoice.id, version: invoice.version },
          });
          onSaved?.({ entity: "invoice", id: invoice.id });
          break;
        }
        case "invoice_update": {
          const values = compact(draft.values);
          const invoice = await financeApi.updateInvoice(org.id, draft.target_id ?? "", {
            ...values,
            customer_id: draft.values.customer_id ?? "",
            version: draft.values.version ?? 0,
          });
          setSaved({
            href: `/invoices/${invoice.id}`,
            label: `Open ${invoice.invoice_number}`,
            message: "Invoice updated.",
          });
          onSaved?.({ entity: "invoice", id: invoice.id });
          break;
        }
        case "expense": {
          const vendor = newContactId ?? draft.values.vendor_id;
          const expense = await financeApi.createExpense(
            org.id,
            {
              ...compact(draft.values),
              ...(vendor ? { vendor_id: vendor } : {}),
            },
            { key: keys.record, allowDuplicate },
          );
          setSaved({
            href: `/expenses/${expense.id}`,
            label: "Open expense",
            message: "Saved as a draft expense.",
            submit: { entity: "expense", id: expense.id, version: expense.version },
          });
          onSaved?.({ entity: "expense", id: expense.id });
          break;
        }
        case "payment": {
          const invoice = await financeApi.recordPayment(
            org.id,
            draft.target_id ?? "",
            compact(draft.values),
          );
          setSaved({
            href: `/invoices/${invoice.id}`,
            label: `Open ${invoice.invoice_number}`,
            message:
              invoice.status === "PAID"
                ? "Payment recorded. The invoice is fully paid."
                : "Payment recorded.",
          });
          onSaved?.({ entity: "invoice", id: invoice.id });
          break;
        }
        default: {
          const kind = CONTACT_KIND[draft.kind];
          const contact = await financeApi.createContact(org.id, kind, compact(draft.values), {
            key: keys.record,
            allowDuplicate,
          });
          setSaved({
            href: `/contacts/${kind}/${contact.id}`,
            label: `Open ${contact.name}`,
            message: `${CONTACT_NOUN[kind].one} added.`,
          });
          onSaved?.({ entity: draft.kind, id: contact.id });
        }
      }
    } catch (e) {
      setDuplicatesAt(step);
      setError(e);
    } finally {
      setPending(false);
    }
  }

  const currency = draft.currency ?? "";
  const lines = "lines" in draft.values ? draft.values.lines : [];
  const action =
    draft.kind === "invoice_update"
      ? "Apply change"
      : draft.kind === "payment"
        ? "Record payment"
      : draft.kind === "customer" || draft.kind === "vendor"
        ? `Add ${CONTACT_NOUN[CONTACT_KIND[draft.kind]].one.toLowerCase()}`
        : "Create draft";

  return (
    <div className="flex flex-col gap-5 border border-line border-l-2 border-l-accent bg-surface p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h3 className="text-[14px] text-fg">{draft.title}</h3>
        {draft.totals && (
          <span className="text-[17px] tabular-nums text-fg">
            {formatMoney(draft.totals.total, currency)}
          </span>
        )}
      </div>

      <Facts items={facts(draft)} />

      {draft.kind !== "invoice_update" && lines.length > 0 && (
        <Lines lines={lines} currency={currency} />
      )}

      {draft.totals &&
        draft.totals.tax_total !== "0" &&
        !/^0(\.0+)?$/.test(draft.totals.tax_total) && (
          <p className="text-right text-[12px] tabular-nums text-muted">
            {formatMoney(draft.totals.subtotal, currency)} + tax{" "}
            {formatMoney(draft.totals.tax_total, currency)}
          </p>
        )}

      {(draft.notes.length > 0 || draft.problems.length > 0) && (
        <ul className="flex flex-col gap-1.5 text-[12px]">
          {draft.problems.map((p) => (
            <li key={p} className="flex gap-2 text-negative">
              <span aria-hidden>■</span>
              {p}
            </li>
          ))}
          {draft.notes.map((n) => (
            <li key={n} className="flex gap-2 text-muted">
              <span aria-hidden className="text-faint">
                ■
              </span>
              {n}
            </li>
          ))}
        </ul>
      )}

      {isPossibleDuplicate(error) ? (
        <DuplicateWarning
          error={error}
          hrefFor={(id) => `${duplicatesAt}/${id}`}
          onConfirm={() => void confirm(true)}
          pending={pending}
        />
      ) : (
        <ApiErrorAlert error={error} />
      )}

      <div className="flex flex-wrap items-center gap-4 border-t border-line pt-4">
        {saved ? (
          <>
            <span className="text-[13px] text-positive">
              {submitted ? "Submitted for approval." : saved.message}
            </span>
            <Link
              href={submitted ? "/approvals" : saved.href}
              className="text-[13px] text-accent underline underline-offset-4"
            >
              {submitted ? "Open approvals" : saved.label}
            </Link>
            {saved.submit && !submitted && (
              <Button
                variant="secondary"
                className="ml-auto"
                disabled={pending}
                onClick={() => void submitForApproval(saved.submit!)}
              >
                Submit for approval
              </Button>
            )}
          </>
        ) : (
          <>
            <Button onClick={() => void confirm()} disabled={!draft.ready || pending}>
              {pending ? "Saving…" : action}
            </Button>
            <span className="text-[12px] text-faint">
              {draft.ready
                ? draft.new_contact
                  ? `Adds ${draft.new_contact.name} as a new ${CONTACT_NOUN[draft.new_contact.kind].one.toLowerCase()} too.`
                  : "Nothing is saved until you confirm."
                : "Fix the points above in a new message."}
            </span>
          </>
        )}
      </div>
    </div>
  );
}
