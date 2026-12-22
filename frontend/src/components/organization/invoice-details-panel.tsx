"use client";

import { useState, type ComponentProps, type FormEvent } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization, useSession } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, Input, Textarea } from "@/components/ui/field";
import { Panel } from "@/components/ui/panel";
import { ApiError } from "@/lib/api/client";
import { canManage, updateOrganization, type InvoiceProfile } from "@/lib/api/organizations";

type Key = keyof InvoiceProfile;
type Values = Record<Key, string>;

const KEYS: Key[] = [
  "legal_name",
  "address",
  "gstin",
  "email",
  "phone",
  "bank_name",
  "account_name",
  "account_number",
  "ifsc",
  "upi_id",
  "terms",
];

const toValues = (p: InvoiceProfile): Values =>
  Object.fromEntries(KEYS.map((k) => [k, p[k] ?? ""])) as Values;

/** What invoice PDFs print about the organisation (backend D-043). Owners and admins edit. */
export function InvoiceDetailsPanel() {
  const org = useOrganization();
  const { refresh } = useSession();
  const editable = canManage(org.role);
  const saved = toValues(org.invoice_profile);
  const [values, setValues] = useState<Values>(saved);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const [done, setDone] = useState(false);
  const changed = KEYS.some((k) => values[k].trim() !== saved[k]);

  const input = (key: Key, props: Omit<ComponentProps<typeof Input>, "id">) => (
    <Input
      id={`invoice-${key}`}
      value={values[key]}
      onChange={(e) => setValues((v) => ({ ...v, [key]: e.target.value }))}
      disabled={!editable}
      {...props}
    />
  );

  async function save(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setError(null);
    setDone(false);
    try {
      await updateOrganization(org.id, {
        invoice_profile: Object.fromEntries(KEYS.map((k) => [k, values[k].trim()])),
        version: org.version,
      });
      await refresh();
      setDone(true);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) await refresh();
      setError(err);
    } finally {
      setPending(false);
    }
  }

  return (
    <Panel title="Invoice details">
      <form onSubmit={save} className="flex flex-col gap-6">
        <p className="text-[13px] text-muted">
          Printed on every invoice PDF. With a GSTIN the PDF is a tax invoice, and your state
          and the customer&rsquo;s place of supply are read from the GSTINs.
        </p>
        {done && <Alert tone="positive">Saved.</Alert>}
        {!editable && <Alert>Only owners and admins can change invoice details.</Alert>}
        <ApiErrorAlert error={error} />

        <div className="grid gap-6 sm:grid-cols-2">
          <Field label="Legal name" htmlFor="invoice-legal_name" hint={`Leave empty to use “${org.name}”.`}>
            {input("legal_name", { maxLength: 200, autoComplete: "organization" })}
          </Field>
          <Field label="GSTIN" htmlFor="invoice-gstin" hint="15 characters, e.g. 29ABCDE1234F1Z5.">
            {input("gstin", { maxLength: 15, className: "uppercase" })}
          </Field>
        </div>
        <Field label="Address" htmlFor="invoice-address">
          <Textarea
            id="invoice-address"
            rows={3}
            maxLength={1000}
            value={values.address}
            onChange={(e) => setValues((v) => ({ ...v, address: e.target.value }))}
            disabled={!editable}
          />
        </Field>
        <div className="grid gap-6 sm:grid-cols-2">
          <Field label="Email" htmlFor="invoice-email">
            {input("email", { type: "email", maxLength: 200 })}
          </Field>
          <Field label="Phone" htmlFor="invoice-phone">
            {input("phone", { type: "tel", maxLength: 200 })}
          </Field>
        </div>

        <div className="grid gap-6 border-t border-line pt-6 sm:grid-cols-2">
          <Field label="Bank" htmlFor="invoice-bank_name">
            {input("bank_name", { maxLength: 200 })}
          </Field>
          <Field label="Account name" htmlFor="invoice-account_name">
            {input("account_name", { maxLength: 200 })}
          </Field>
          <Field label="Account number" htmlFor="invoice-account_number">
            {input("account_number", { maxLength: 200, inputMode: "numeric" })}
          </Field>
          <Field label="IFSC" htmlFor="invoice-ifsc" hint="11 characters, e.g. HDFC0001234.">
            {input("ifsc", { maxLength: 11, className: "uppercase" })}
          </Field>
          <Field label="UPI ID" htmlFor="invoice-upi_id" hint="e.g. company@hdfcbank.">
            {input("upi_id", { maxLength: 200 })}
          </Field>
        </div>

        <Field label="Terms" htmlFor="invoice-terms" hint="Printed at the foot of every invoice.">
          <Textarea
            id="invoice-terms"
            rows={2}
            maxLength={1000}
            value={values.terms}
            onChange={(e) => setValues((v) => ({ ...v, terms: e.target.value }))}
            disabled={!editable}
          />
        </Field>

        {editable && (
          <div>
            <Button type="submit" disabled={pending || !changed}>
              {pending ? "Saving…" : "Save invoice details"}
            </Button>
          </div>
        )}
      </form>
    </Panel>
  );
}
