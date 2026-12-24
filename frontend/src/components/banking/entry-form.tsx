"use client";

import { useState, type FormEvent } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization } from "@/components/session/session-provider";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { Segmented } from "@/components/ui/segmented";
import { bankingApi } from "@/lib/api/banking";
import { fieldErrors } from "@/lib/api/errors";
import { todayIso } from "@/lib/money";
import { AccountSelect } from "./account-select";
import { defaultAccountId, useAccounts } from "./use-accounts";

export type EntryMode = "in" | "out" | "transfer";

const MODES = [
  { value: "in", label: "Money in" },
  { value: "out", label: "Money out" },
  { value: "transfer", label: "Transfer" },
] as const;

interface EntryFormProps {
  mode?: EntryMode;
  accountId?: string;
  onSaved: (accountId: string) => void;
  onCancel: () => void;
}

/**
 * Money that isn't an invoice or a bill: owner's capital, bank charges, interest,
 * or moving money between accounts (cash deposited, cash withdrawn).
 */
export function EntryForm({ mode: initialMode = "in", accountId, onSaved, onCancel }: EntryFormProps) {
  const org = useOrganization();
  const accounts = useAccounts();
  const [mode, setMode] = useState<EntryMode>(initialMode);
  const [account, setAccount] = useState(accountId ?? "");
  const [to, setTo] = useState("");
  const [date, setDate] = useState(todayIso());
  const [amount, setAmount] = useState("");
  const [party, setParty] = useState("");
  const [reference, setReference] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const [key] = useState(() => crypto.randomUUID());
  const errors = fieldErrors(error);

  const list = accounts.data;
  const from = account || defaultAccountId(list);
  const fromAccount = list?.find((a) => a.id === from);
  const others = (list ?? []).filter(
    (a) => a.id !== from && (!fromAccount || a.currency === fromAccount.currency),
  );
  const target = others.some((a) => a.id === to) ? to : (others[0]?.id ?? "");

  async function submit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      if (mode === "transfer") {
        await bankingApi.transfer(
          org.id,
          {
            from_account_id: from,
            to_account_id: target,
            transaction_date: date,
            amount: amount.trim(),
            reference: reference.trim() || undefined,
            description: description.trim() || undefined,
          },
          `${key}:transfer`,
        );
      } else {
        await bankingApi.recordEntry(
          org.id,
          {
            kind: mode === "in" ? "DEPOSIT" : "WITHDRAWAL",
            account_id: from,
            transaction_date: date,
            amount: amount.trim(),
            party: party.trim() || undefined,
            reference: reference.trim() || undefined,
            description: description.trim() || undefined,
          },
          `${key}:${mode}`,
        );
      }
      onSaved(from);
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  const transfer = mode === "transfer";
  const ready = Boolean(from && amount.trim() && (!transfer || target));

  return (
    <form onSubmit={submit} className="flex flex-col gap-8" noValidate>
      <Segmented label="Entry" options={MODES} value={mode} onChange={setMode} />
      <p className="-mt-4 max-w-2xl text-[13px] leading-relaxed text-muted">
        {mode === "in" &&
          "Money that isn't an invoice payment: owner's capital, a loan received, interest, a refund."}
        {mode === "out" &&
          "Money that isn't a recorded bill: bank charges, owner's drawings, a loan repayment. For bills, record an expense and mark it paid."}
        {transfer &&
          "Move money between your own accounts, e.g. cash withdrawn from HDFC (HDFC → Cash) or cash deposited (Cash → HDFC)."}
      </p>
      <div className="grid gap-5 md:grid-cols-3">
        <AccountSelect
          id="t-account"
          label={transfer ? "From" : mode === "in" ? "Into account" : "From account"}
          accounts={list}
          value={from}
          onChange={setAccount}
          error={errors.account_id ?? errors.from_account_id}
        />
        {transfer && (
          <AccountSelect
            id="t-to"
            label="To"
            accounts={others}
            value={target}
            onChange={setTo}
            currency={fromAccount?.currency}
            error={errors.to_account_id}
          />
        )}
        <Field
          label="Amount"
          htmlFor="t-amount"
          hint={fromAccount?.currency}
          error={errors.amount}
        >
          <Input
            id="t-amount"
            inputMode="decimal"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            placeholder="0.00"
            required
          />
        </Field>
        <Field label="Date" htmlFor="t-date" error={errors.transaction_date}>
          <Input id="t-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
        {!transfer && (
          <Field
            label={mode === "in" ? "Received from" : "Paid to"}
            htmlFor="t-party"
            hint="Optional"
            error={errors.party}
          >
            <Input
              id="t-party"
              value={party}
              onChange={(e) => setParty(e.target.value)}
              maxLength={200}
            />
          </Field>
        )}
        <Field
          label="Reference"
          htmlFor="t-ref"
          hint="Optional. UTR, cheque or UPI number"
          error={errors.reference}
        >
          <Input
            id="t-ref"
            value={reference}
            onChange={(e) => setReference(e.target.value)}
            maxLength={50}
          />
        </Field>
        <div className="md:col-span-3">
          <Field label="Description" htmlFor="t-desc" hint="Optional" error={errors.description}>
            <Input
              id="t-desc"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              maxLength={2000}
            />
          </Field>
        </div>
      </div>

      <ApiErrorAlert error={error} />

      <div className="flex justify-end gap-3 border-t border-line pt-6">
        <Button variant="ghost" onClick={onCancel} disabled={pending}>
          Cancel
        </Button>
        <Button type="submit" disabled={pending || !ready}>
          {pending ? "Saving…" : transfer ? "Transfer" : "Record"}
        </Button>
      </div>
    </form>
  );
}
