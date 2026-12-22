"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { useOrganization } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { fieldErrors } from "@/lib/api/errors";
import { financeApi, type Customer, type Invoice } from "@/lib/api/finance";
import type { InvoiceProposal } from "@/lib/api/documents";
import { todayIso } from "@/lib/money";
import { useResource } from "@/lib/use-resource";
import { ApiErrorAlert } from "./api-error-alert";
import {
  LineEditor,
  linesFrom,
  linesFromInputs,
  toLineInputs,
  type LineDraft,
} from "./line-editor";
import { minorUnitsOf, useFinanceReference } from "./use-finance-reference";

interface InvoiceFormProps {
  /** A draft to edit; omit to create a new invoice. */
  initial?: Invoice;
  /** Pre-select a customer (e.g. from a customer's page). */
  customerId?: string;
  /** Values proposed from an uploaded document; saving links the document. */
  fromDocument?: { id: string; values: InvoiceProposal["values"] };
  onSaved: (invoice: Invoice) => void;
  onCancel: () => void;
}

export function InvoiceForm({
  initial,
  customerId,
  fromDocument,
  onSaved,
  onCancel,
}: InvoiceFormProps) {
  const draft = fromDocument?.values;
  const org = useOrganization();
  const reference = useFinanceReference();
  const customers = useResource(
    () => financeApi.listContacts<Customer>(org.id, "customers"),
    `customers:${org.id}`,
  );

  const [customer, setCustomer] = useState(
    initial?.customer_id ?? customerId ?? draft?.customer_id ?? "",
  );
  const [number, setNumber] = useState(initial?.invoice_number ?? draft?.invoice_number ?? "");
  const [issueDate, setIssueDate] = useState(
    initial?.issue_date ?? draft?.issue_date ?? todayIso(),
  );
  const [dueDate, setDueDate] = useState(initial?.due_date ?? draft?.due_date ?? "");
  const [currency, setCurrency] = useState(initial?.currency ?? draft?.currency ?? "");
  const [notes, setNotes] = useState(initial?.notes ?? draft?.notes ?? "");
  const [lines, setLines] = useState<LineDraft[]>(() =>
    initial ? linesFrom(initial.lines) : linesFromInputs(draft?.lines),
  );
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const [key] = useState(() => crypto.randomUUID());
  const errors = fieldErrors(error);

  const selected = customers.data?.find((c) => c.id === customer);
  const effectiveCurrency = currency || selected?.currency || org.base_currency;
  const terms = selected?.payment_terms_days ?? reference?.default_payment_terms_days ?? 30;

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    const input = {
      customer_id: customer,
      invoice_number: number,
      issue_date: issueDate,
      due_date: dueDate,
      currency,
      notes,
      lines: toLineInputs(lines),
    };
    try {
      const saved = initial
        ? await financeApi.updateInvoice(org.id, initial.id, { ...input, version: initial.version })
        : await financeApi.createInvoice(org.id, { ...input, document_id: fromDocument?.id }, key);
      onSaved(saved);
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  if (customers.data && customers.data.length === 0 && !initial) {
    return (
      <Alert>
        Add a customer before creating an invoice.{" "}
        <Link href="/contacts/customers/new" className="text-accent underline underline-offset-4">
          Add customer
        </Link>
      </Alert>
    );
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-8" noValidate>
      <div className="grid gap-5 md:grid-cols-3">
        <div className="md:col-span-2">
          <Field label="Customer" htmlFor="i-customer" error={errors.customer_id}>
            <Select
              id="i-customer"
              value={customer}
              onChange={(e) => setCustomer(e.target.value)}
              required
            >
              <option value="" disabled>
                {customers.data ? "Choose a customer" : "Loading…"}
              </option>
              {customers.data?.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
              {initial?.customer && !customers.data?.some((c) => c.id === initial.customer_id) && (
                <option value={initial.customer_id}>{initial.customer.name} (archived)</option>
              )}
            </Select>
          </Field>
        </div>
        <Field
          label="Invoice number"
          htmlFor="i-number"
          hint={initial ? undefined : "Blank for the next number"}
          error={errors.invoice_number}
        >
          <Input
            id="i-number"
            value={number}
            onChange={(e) => setNumber(e.target.value)}
            placeholder="Automatic"
            maxLength={50}
          />
        </Field>
        <Field label="Issue date" htmlFor="i-issue" error={errors.issue_date}>
          <Input
            id="i-issue"
            type="date"
            value={issueDate}
            onChange={(e) => setIssueDate(e.target.value)}
            required
          />
        </Field>
        <Field
          label="Due date"
          htmlFor="i-due"
          hint={dueDate ? undefined : `Blank: ${terms} days after issue`}
          error={errors.due_date}
        >
          <Input
            id="i-due"
            type="date"
            value={dueDate}
            min={issueDate}
            onChange={(e) => setDueDate(e.target.value)}
          />
        </Field>
        <Field label="Currency" htmlFor="i-currency" error={errors.currency}>
          <Select id="i-currency" value={currency} onChange={(e) => setCurrency(e.target.value)}>
            <option value="">
              {selected?.currency ? `Customer's (${selected.currency})` : `Default (${org.base_currency})`}
            </option>
            {reference?.currencies.map((c) => (
              <option key={c.code} value={c.code}>
                {c.code}
              </option>
            ))}
          </Select>
        </Field>
      </div>

      <LineEditor
        lines={lines}
        onChange={setLines}
        currency={effectiveCurrency}
        minorUnits={minorUnitsOf(reference, effectiveCurrency)}
        errors={errors}
        disabled={pending}
      />

      <Field label="Notes" htmlFor="i-notes" hint="Shown on the invoice" error={errors.notes}>
        <Textarea
          id="i-notes"
          rows={3}
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          maxLength={2000}
        />
      </Field>

      <ApiErrorAlert error={error} />

      <div className="flex justify-end gap-3 border-t border-line pt-6">
        <Button variant="ghost" onClick={onCancel} disabled={pending}>
          Cancel
        </Button>
        <Button type="submit" disabled={pending || !customer}>
          {pending ? "Saving…" : initial ? "Save draft" : "Create draft"}
        </Button>
      </div>
    </form>
  );
}
