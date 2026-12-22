"use client";

import { useState, type FormEvent } from "react";
import { useOrganization } from "@/components/session/session-provider";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { fieldErrors } from "@/lib/api/errors";
import { financeApi, type Contact, type ContactInput, type ContactKind } from "@/lib/api/finance";
import { ApiErrorAlert } from "./api-error-alert";
import { DuplicateWarning, isPossibleDuplicate } from "./duplicate-warning";
import { useFinanceReference } from "./use-finance-reference";

interface ContactFormProps {
  kind: ContactKind;
  /** Omit to create a new contact. */
  initial?: Contact;
  onSaved: (contact: Contact) => void;
  onCancel?: () => void;
}

type Values = Record<
  "name" | "email" | "phone" | "tax_id" | "currency" | "payment_terms_days" | "notes" | "address",
  string
>;

function valuesOf(kind: ContactKind, c?: Contact): Values {
  const address = c ? ("billing_address" in c ? c.billing_address : c.address) : null;
  return {
    name: c?.name ?? "",
    email: c?.email ?? "",
    phone: c?.phone ?? "",
    tax_id: c?.tax_id ?? "",
    currency: c?.currency ?? "",
    payment_terms_days: c?.payment_terms_days?.toString() ?? "",
    notes: c?.notes ?? "",
    address: address ?? "",
  };
}

function inputOf(kind: ContactKind, v: Values): ContactInput {
  return {
    name: v.name,
    email: v.email,
    phone: v.phone,
    tax_id: v.tax_id,
    currency: v.currency,
    payment_terms_days: v.payment_terms_days === "" ? null : Number(v.payment_terms_days),
    notes: v.notes,
    ...(kind === "customers" ? { billing_address: v.address } : { address: v.address }),
  };
}

/** Create or edit a customer or vendor. */
export function ContactForm({ kind, initial, onSaved, onCancel }: ContactFormProps) {
  const org = useOrganization();
  const reference = useFinanceReference();
  const [values, setValues] = useState(() => valuesOf(kind, initial));
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const [key] = useState(() => crypto.randomUUID());
  const errors = fieldErrors(error);
  const noun = kind === "customers" ? "customer" : "vendor";

  const set = (field: keyof Values) => (e: { target: { value: string } }) =>
    setValues((v) => ({ ...v, [field]: e.target.value }));

  async function save(allowDuplicate = false) {
    setPending(true);
    setError(null);
    try {
      const input = inputOf(kind, values);
      const saved = initial
        ? await financeApi.updateContact(org.id, kind, initial.id, { ...input, version: initial.version }, { allowDuplicate })
        : await financeApi.createContact(org.id, kind, input, { allowDuplicate, key });
      onSaved(saved);
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    void save();
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-6" noValidate>
      <div className="grid gap-5 md:grid-cols-2">
        <div className="md:col-span-2">
          <Field label="Name" htmlFor="c-name" error={errors.name}>
            <Input id="c-name" value={values.name} onChange={set("name")} required maxLength={200} autoFocus={!initial} />
          </Field>
        </div>
        <Field label="Email" htmlFor="c-email" error={errors.email}>
          <Input id="c-email" type="email" value={values.email} onChange={set("email")} maxLength={254} />
        </Field>
        <Field label="Phone" htmlFor="c-phone" error={errors.phone}>
          <Input id="c-phone" type="tel" value={values.phone} onChange={set("phone")} maxLength={50} />
        </Field>
        <Field label="Tax ID" htmlFor="c-tax" hint="GSTIN, VAT or EIN" error={errors.tax_id}>
          <Input id="c-tax" value={values.tax_id} onChange={set("tax_id")} maxLength={50} />
        </Field>
        <Field label="Currency" htmlFor="c-currency" error={errors.currency}>
          <Select id="c-currency" value={values.currency} onChange={set("currency")}>
            <option value="">Organisation default ({org.base_currency})</option>
            {reference?.currencies.map((c) => (
              <option key={c.code} value={c.code}>
                {c.code}
              </option>
            ))}
          </Select>
        </Field>
        <Field
          label="Payment terms (days)"
          htmlFor="c-terms"
          hint={`Blank uses ${reference?.default_payment_terms_days ?? 30} days`}
          error={errors.payment_terms_days}
        >
          <Input id="c-terms" inputMode="numeric" value={values.payment_terms_days} onChange={set("payment_terms_days")} />
        </Field>
        <div className="md:col-span-2">
          <Field
            label={kind === "customers" ? "Billing address" : "Address"}
            htmlFor="c-address"
            error={errors.billing_address ?? errors.address}
          >
            <Textarea id="c-address" rows={3} value={values.address} onChange={set("address")} maxLength={2000} />
          </Field>
        </div>
        <div className="md:col-span-2">
          <Field label="Notes" htmlFor="c-notes" error={errors.notes}>
            <Textarea id="c-notes" rows={3} value={values.notes} onChange={set("notes")} maxLength={2000} />
          </Field>
        </div>
      </div>

      {isPossibleDuplicate(error) ? (
        <DuplicateWarning
          error={error}
          hrefFor={(id) => `/contacts/${kind}/${id}`}
          onConfirm={() => void save(true)}
          pending={pending}
        />
      ) : (
        <ApiErrorAlert error={error} />
      )}

      <div className="flex justify-end gap-3 border-t border-line pt-6">
        {onCancel && (
          <Button variant="ghost" onClick={onCancel} disabled={pending}>
            Cancel
          </Button>
        )}
        <Button type="submit" disabled={pending || !values.name.trim()}>
          {pending ? "Saving…" : initial ? "Save changes" : `Add ${noun}`}
        </Button>
      </div>
    </form>
  );
}
