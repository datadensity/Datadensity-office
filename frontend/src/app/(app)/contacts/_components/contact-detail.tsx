"use client";

import Link from "next/link";
import { notFound } from "next/navigation";
import { useState } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { ContactForm } from "@/components/finance/contact-form";
import { CONTACT_NOUN, isContactKind } from "@/components/finance/contact-kind";
import { Money } from "@/components/finance/money";
import { StatusBadge } from "@/components/finance/status-badge";
import { useOrganization } from "@/components/session/session-provider";
import { Badge } from "@/components/ui/badge";
import { BackLink } from "@/components/ui/back-link";
import { Button, ButtonLink } from "@/components/ui/button";
import { Loading } from "@/components/ui/loading";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { ApiError } from "@/lib/api/client";
import {
  financeApi,
  type Contact,
  type ContactKind,
  type CustomerHistory,
  type VendorHistory,
} from "@/lib/api/finance";
import { canManage } from "@/lib/api/organizations";
import { formatDate } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

type History = CustomerHistory | VendorHistory;

function contactOf(h: History): Contact {
  return "customer" in h ? h.customer : h.vendor;
}

export function ContactDetail({ kind, id }: { kind: string; id: string }) {
  if (!isContactKind(kind)) notFound();
  return <ContactDetailView kind={kind} id={id} />;
}

function ContactDetailView({ kind, id }: { kind: ContactKind; id: string }) {
  const org = useOrganization();
  const noun = CONTACT_NOUN[kind];
  const history = useResource<History>(
    () =>
      kind === "customers"
        ? financeApi.customerHistory(org.id, id)
        : financeApi.vendorHistory(org.id, id),
    `${org.id}:${kind}:${id}`,
  );
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);

  if (history.error instanceof ApiError && history.error.status === 404) notFound();
  if (!history.data) {
    return history.error ? <ApiErrorAlert error={history.error} /> : <Loading />;
  }

  const contact = contactOf(history.data);
  const archived = contact.status === "ARCHIVED";

  async function toggleArchived() {
    setPending(true);
    setError(null);
    try {
      await financeApi.setArchived(org.id, kind, id, !archived, contact.version);
      await history.reload();
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  const address = "billing_address" in contact ? contact.billing_address : contact.address;
  const details: [string, string | null][] = [
    ["Email", contact.email],
    ["Phone", contact.phone],
    ["Tax ID", contact.tax_id],
    ["Currency", contact.currency ?? `${org.base_currency} (organisation default)`],
    ["Payment terms", contact.payment_terms_days != null ? `${contact.payment_terms_days} days` : null],
    [kind === "customers" ? "Billing address" : "Address", address],
    ["Notes", contact.notes],
  ];

  return (
    <div className="flex flex-col gap-8">
      <BackLink href={`/contacts?type=${kind}`}>{noun.many}</BackLink>
      <PageHeader
        eyebrow={noun.one}
        title={contact.name}
        actions={
          <>
            {!archived &&
              (kind === "customers" ? (
                <ButtonLink href={`/invoices/new?customer=${id}`}>New invoice</ButtonLink>
              ) : (
                <ButtonLink href={`/expenses/new?vendor=${id}`}>Record expense</ButtonLink>
              ))}
            {!editing && (
              <Button variant="secondary" onClick={() => setEditing(true)}>
                Edit
              </Button>
            )}
          </>
        }
      />

      <ApiErrorAlert error={error} />

      {editing ? (
        <Panel title={`Edit ${noun.one.toLowerCase()}`}>
          <ContactForm
            kind={kind}
            initial={contact}
            onSaved={() => {
              setEditing(false);
              void history.reload();
            }}
            onCancel={() => setEditing(false)}
          />
        </Panel>
      ) : (
        <div className="grid gap-6 lg:grid-cols-3">
          <Panel
            title="Details"
            action={archived ? <Badge>Archived</Badge> : undefined}
            className="lg:col-span-2"
          >
            <dl className="grid gap-x-8 gap-y-4 text-[13px] sm:grid-cols-[10rem_1fr]">
              {details.map(([label, value]) => (
                <div key={label} className="contents">
                  <dt className="text-muted">{label}</dt>
                  <dd className="whitespace-pre-line text-fg">{value || "—"}</dd>
                </div>
              ))}
            </dl>
            {canManage(org.role) && (
              <div className="mt-6 flex border-t border-line pt-5">
                <Button
                  variant={archived ? "secondary" : "danger"}
                  onClick={() => void toggleArchived()}
                  disabled={pending}
                >
                  {archived ? "Restore" : "Archive"}
                </Button>
              </div>
            )}
          </Panel>
          <Totals history={history.data} />
        </div>
      )}

      <Panel title={kind === "customers" ? "Invoices" : "Expenses"}>
        <HistoryTable history={history.data} />
      </Panel>
    </div>
  );
}

function Totals({ history }: { history: History }) {
  const rows =
    "invoices" in history
      ? history.totals.map((t) => ({
          currency: t.currency,
          figures: [
            ["Invoiced", t.invoiced],
            ["Paid", t.paid],
            ["Outstanding", t.outstanding],
          ] as const,
        }))
      : history.totals.map((t) => ({
          currency: t.currency,
          figures: [
            ["Total spent", t.total],
            ["Unpaid", t.unpaid],
          ] as const,
        }));
  return (
    <Panel title="Totals">
      {rows.length === 0 ? (
        <p className="text-[13px] text-muted">Nothing recorded yet.</p>
      ) : (
        <div className="flex flex-col gap-5">
          {rows.map((r) => (
            <dl key={r.currency} className="grid grid-cols-[1fr_auto] gap-y-2 text-[13px]">
              {r.figures.map(([label, value]) => (
                <div key={label} className="contents">
                  <dt className="text-muted">{label}</dt>
                  <dd className="text-right">
                    <Money amount={value} currency={r.currency} />
                  </dd>
                </div>
              ))}
            </dl>
          ))}
        </div>
      )}
    </Panel>
  );
}

function HistoryTable({ history }: { history: History }) {
  if ("invoices" in history) {
    if (history.invoices.length === 0)
      return <p className="text-[13px] text-muted">No invoices yet.</p>;
    return (
      <Table>
        <thead>
          <tr>
            <Th>Number</Th>
            <Th>Issued</Th>
            <Th>Status</Th>
            <Th align="right">Total</Th>
            <Th align="right">Due</Th>
          </tr>
        </thead>
        <tbody>
          {history.invoices.map((i) => (
            <Tr key={i.id}>
              <Td>
                <Link href={`/invoices/${i.id}`} className="hover:text-accent hover:underline">
                  {i.invoice_number}
                </Link>
              </Td>
              <Td className="text-muted">{formatDate(i.issue_date)}</Td>
              <Td>
                <StatusBadge status={i.status} />
              </Td>
              <Td align="right">
                <Money amount={i.total} currency={i.currency} />
              </Td>
              <Td align="right" className="text-muted">
                <Money amount={i.balance_due} currency={i.currency} />
              </Td>
            </Tr>
          ))}
        </tbody>
      </Table>
    );
  }
  if (history.expenses.length === 0)
    return <p className="text-[13px] text-muted">No expenses yet.</p>;
  return (
    <Table>
      <thead>
        <tr>
          <Th>Date</Th>
          <Th>Category</Th>
          <Th>Status</Th>
          <Th>Payment</Th>
          <Th align="right">Total</Th>
        </tr>
      </thead>
      <tbody>
        {history.expenses.map((e) => (
          <Tr key={e.id}>
            <Td>
              <Link href={`/expenses/${e.id}`} className="hover:text-accent hover:underline">
                {formatDate(e.expense_date)}
              </Link>
            </Td>
            <Td className="text-muted">{e.category}</Td>
            <Td>
              <StatusBadge status={e.status} />
            </Td>
            <Td>
              <StatusBadge status={e.payment_status} />
            </Td>
            <Td align="right">
              <Money amount={e.total} currency={e.currency} />
            </Td>
          </Tr>
        ))}
      </tbody>
    </Table>
  );
}
