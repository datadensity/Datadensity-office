"use client";

import { useState, type FormEvent } from "react";
import { AccountSelect } from "@/components/banking/account-select";
import { defaultAccountId, useAccounts } from "@/components/banking/use-accounts";
import { useOrganization } from "@/components/session/session-provider";
import { Button } from "@/components/ui/button";
import { Field, Input, Select } from "@/components/ui/field";
import { fieldErrors } from "@/lib/api/errors";
import { financeApi, type Expense, type PaymentStatus, type Vendor } from "@/lib/api/finance";
import type { ExpenseProposal } from "@/lib/api/documents";
import { todayIso } from "@/lib/money";
import { useResource } from "@/lib/use-resource";
import { ApiErrorAlert } from "./api-error-alert";
import { DuplicateWarning, isPossibleDuplicate } from "./duplicate-warning";
import {
  LineEditor,
  linesFrom,
  linesFromInputs,
  toLineInputs,
  type LineDraft,
} from "./line-editor";
import { minorUnitsOf, useFinanceReference } from "./use-finance-reference";

interface ExpenseFormProps {
  initial?: Expense;
  vendorId?: string;
  /** Values proposed from an uploaded document; saving links the document. */
  fromDocument?: { id: string; values: ExpenseProposal["values"] };
  onSaved: (expense: Expense) => void;
  onCancel: () => void;
}

export function ExpenseForm({
  initial,
  vendorId,
  fromDocument,
  onSaved,
  onCancel,
}: ExpenseFormProps) {
  const draft = fromDocument?.values;
  const org = useOrganization();
  const reference = useFinanceReference();
  const vendors = useResource(
    () => financeApi.listContacts<Vendor>(org.id, "vendors"),
    `vendors:${org.id}`,
  );

  const [vendor, setVendor] = useState(
    initial?.vendor_id ?? vendorId ?? draft?.vendor_id ?? "",
  );
  const [date, setDate] = useState(initial?.expense_date ?? draft?.expense_date ?? todayIso());
  const [category, setCategory] = useState(initial?.category ?? draft?.category ?? "");
  const [billNumber, setBillNumber] = useState(initial?.reference ?? draft?.reference ?? "");
  const [description, setDescription] = useState(
    initial?.description ?? draft?.description ?? "",
  );
  const [currency, setCurrency] = useState(initial?.currency ?? draft?.currency ?? "");
  const [paymentStatus, setPaymentStatus] = useState<PaymentStatus>(
    initial?.payment_status ?? draft?.payment_status ?? "UNPAID",
  );
  const accounts = useAccounts();
  const [paidFrom, setPaidFrom] = useState(initial?.payment?.account_id ?? "");
  const [lines, setLines] = useState<LineDraft[]>(() =>
    initial ? linesFrom(initial.lines) : linesFromInputs(draft?.lines),
  );
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const [key] = useState(() => crypto.randomUUID());
  const errors = fieldErrors(error);

  const selected = vendors.data?.find((v) => v.id === vendor);
  const effectiveCurrency = currency || selected?.currency || org.base_currency;
  // Banking is optional: with no accounts a paid expense is just marked paid.
  const banking = (accounts.data?.length ?? 0) > 0;
  const paid = paymentStatus === "PAID";
  const account = paidFrom || defaultAccountId(accounts.data, effectiveCurrency);

  async function save(allowDuplicate = false) {
    setPending(true);
    setError(null);
    const input = {
      vendor_id: vendor,
      expense_date: date,
      category,
      reference: billNumber,
      description,
      currency,
      payment_status: paymentStatus,
      payment_account_id: paid && banking ? account || undefined : undefined,
      lines: toLineInputs(lines),
    };
    try {
      const saved = initial
        ? await financeApi.updateExpense(
            org.id,
            initial.id,
            { ...input, version: initial.version },
            { allowDuplicate },
          )
        : await financeApi.createExpense(
            org.id,
            { ...input, document_id: fromDocument?.id },
            { allowDuplicate, key },
          );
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
    <form onSubmit={handleSubmit} className="flex flex-col gap-8" noValidate>
      <div className="grid gap-5 md:grid-cols-3">
        <div className="md:col-span-2">
          <Field label="Vendor" htmlFor="e-vendor" hint="Optional" error={errors.vendor_id}>
            <Select id="e-vendor" value={vendor} onChange={(e) => setVendor(e.target.value)}>
              <option value="">{vendors.data ? "No vendor" : "Loading…"}</option>
              {vendors.data?.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.name}
                </option>
              ))}
              {initial?.vendor && !vendors.data?.some((v) => v.id === initial.vendor_id) && (
                <option value={initial.vendor.id}>{initial.vendor.name} (archived)</option>
              )}
            </Select>
          </Field>
        </div>
        <Field label="Date" htmlFor="e-date" error={errors.expense_date}>
          <Input
            id="e-date"
            type="date"
            value={date}
            onChange={(e) => setDate(e.target.value)}
            required
          />
        </Field>
        <Field label="Category" htmlFor="e-category" error={errors.category}>
          <Select
            id="e-category"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            required
          >
            <option value="" disabled>
              Choose a category
            </option>
            {reference?.expense_categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </Select>
        </Field>
        <Field
          label="Bill / receipt number"
          htmlFor="e-ref"
          hint="Helps catch duplicates"
          error={errors.reference}
        >
          <Input
            id="e-ref"
            value={billNumber}
            onChange={(e) => setBillNumber(e.target.value)}
            maxLength={50}
          />
        </Field>
        <Field label="Payment" htmlFor="e-paid" error={errors.payment_status}>
          <Select
            id="e-paid"
            value={paymentStatus}
            onChange={(e) => setPaymentStatus(e.target.value as PaymentStatus)}
          >
            <option value="UNPAID">Not paid yet</option>
            <option value="PAID">Already paid</option>
          </Select>
        </Field>
        {paid && banking && (
          <AccountSelect
            id="e-paid-from"
            label="Paid from"
            accounts={accounts.data}
            value={account}
            onChange={setPaidFrom}
            currency={effectiveCurrency}
            error={errors.payment_account_id}
          />
        )}
        <Field label="Currency" htmlFor="e-currency" error={errors.currency}>
          <Select id="e-currency" value={currency} onChange={(e) => setCurrency(e.target.value)}>
            <option value="">
              {selected?.currency ? `Vendor's (${selected.currency})` : `Default (${org.base_currency})`}
            </option>
            {reference?.currencies.map((c) => (
              <option key={c.code} value={c.code}>
                {c.code}
              </option>
            ))}
          </Select>
        </Field>
        <div className="md:col-span-2">
          <Field label="Description" htmlFor="e-desc" error={errors.description}>
            <Input
              id="e-desc"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              maxLength={2000}
            />
          </Field>
        </div>
      </div>

      <LineEditor
        lines={lines}
        onChange={setLines}
        currency={effectiveCurrency}
        minorUnits={minorUnitsOf(reference, effectiveCurrency)}
        errors={errors}
        disabled={pending}
      />

      {isPossibleDuplicate(error) ? (
        <DuplicateWarning
          error={error}
          hrefFor={(id) => `/expenses/${id}`}
          onConfirm={() => void save(true)}
          pending={pending}
        />
      ) : (
        <ApiErrorAlert error={error} />
      )}

      <div className="flex justify-end gap-3 border-t border-line pt-6">
        <Button variant="ghost" onClick={onCancel} disabled={pending}>
          Cancel
        </Button>
        <Button type="submit" disabled={pending || !category}>
          {pending ? "Saving…" : initial ? "Save draft" : "Record expense"}
        </Button>
      </div>
    </form>
  );
}
