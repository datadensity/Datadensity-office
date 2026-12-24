"use client";

import { useState, type FormEvent } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useFinanceReference } from "@/components/finance/use-finance-reference";
import { useOrganization } from "@/components/session/session-provider";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { Segmented } from "@/components/ui/segmented";
import {
  ACCOUNT_KINDS,
  bankingApi,
  type AccountInput,
  type AccountKind,
  type BankAccount,
} from "@/lib/api/banking";
import { fieldErrors } from "@/lib/api/errors";
import { todayIso } from "@/lib/money";

interface AccountFormProps {
  initial?: BankAccount;
  onSaved: (account: BankAccount) => void;
  onCancel: () => void;
}

export function AccountForm({ initial, onSaved, onCancel }: AccountFormProps) {
  const org = useOrganization();
  const reference = useFinanceReference();
  const [kind, setKind] = useState<AccountKind>(initial?.kind ?? "BANK");
  const [name, setName] = useState(initial?.name ?? "");
  const [bankName, setBankName] = useState(initial?.bank_name ?? "");
  const [number, setNumber] = useState(initial?.account_number ?? "");
  const [ifsc, setIfsc] = useState(initial?.ifsc ?? "");
  const [currency, setCurrency] = useState(initial?.currency ?? org.base_currency);
  const [opening, setOpening] = useState(initial?.opening_balance ?? "0");
  const [openingDate, setOpeningDate] = useState(initial?.opening_date ?? todayIso());
  const [notes, setNotes] = useState(initial?.notes ?? "");
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const [key] = useState(() => crypto.randomUUID());
  const errors = fieldErrors(error);
  const bank = kind === "BANK";
  const hasActivity = Boolean(
    initial && (Number(initial.money_in) > 0 || Number(initial.money_out) > 0),
  );

  async function submit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    const input: AccountInput = {
      name: name.trim(),
      kind,
      bank_name: bank || kind === "CARD" ? bankName.trim() || undefined : undefined,
      account_number: number.trim() || undefined,
      ifsc: bank ? ifsc.trim() || undefined : undefined,
      currency,
      opening_balance: opening.trim() || "0",
      opening_date: openingDate,
      notes: notes.trim() || undefined,
    };
    try {
      const saved = initial
        ? await bankingApi.updateAccount(org.id, initial.id, { ...input, version: initial.version })
        : await bankingApi.createAccount(org.id, input, key);
      onSaved(saved);
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  const placeholder: Record<AccountKind, string> = {
    BANK: "HDFC Current",
    CASH: "Cash in hand",
    CARD: "HDFC Credit Card",
    WALLET: "Paytm",
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-8" noValidate>
      <Segmented label="Type" options={ACCOUNT_KINDS} value={kind} onChange={setKind} />
      <div className="grid gap-5 md:grid-cols-3">
        <div className="md:col-span-2">
          <Field
            label="Account name"
            htmlFor="a-name"
            hint="What you call it. The Copilot understands this name, e.g. “into HDFC”."
            error={errors.name}
          >
            <Input
              id="a-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={placeholder[kind]}
              maxLength={200}
              required
              autoFocus
            />
          </Field>
        </div>
        <Field
          label="Currency"
          htmlFor="a-currency"
          hint={hasActivity ? "Fixed once money has moved" : undefined}
          error={errors.currency}
        >
          <Select
            id="a-currency"
            value={currency}
            onChange={(e) => setCurrency(e.target.value)}
            disabled={hasActivity}
          >
            {!reference && <option value={currency}>{currency}</option>}
            {reference?.currencies.map((c) => (
              <option key={c.code} value={c.code}>
                {c.code}
              </option>
            ))}
          </Select>
        </Field>
        {(bank || kind === "CARD") && (
          <Field label="Bank" htmlFor="a-bank" hint="Optional" error={errors.bank_name}>
            <Input
              id="a-bank"
              value={bankName}
              onChange={(e) => setBankName(e.target.value)}
              placeholder="HDFC Bank"
              maxLength={50}
            />
          </Field>
        )}
        {kind !== "CASH" && (
          <Field
            label={kind === "WALLET" ? "Wallet ID / UPI" : "Account / card number"}
            htmlFor="a-number"
            hint="Optional. The last 4 digits are enough."
            error={errors.account_number}
          >
            <Input
              id="a-number"
              value={number}
              onChange={(e) => setNumber(e.target.value)}
              maxLength={50}
            />
          </Field>
        )}
        {bank && (
          <Field label="IFSC" htmlFor="a-ifsc" hint="Optional" error={errors.ifsc}>
            <Input
              id="a-ifsc"
              value={ifsc}
              onChange={(e) => setIfsc(e.target.value.toUpperCase())}
              placeholder="HDFC0001234"
              maxLength={11}
            />
          </Field>
        )}
        <Field
          label="Opening balance"
          htmlFor="a-opening"
          hint={
            kind === "CARD"
              ? "What you owe today, as a negative number"
              : "What the account holds on the date below"
          }
          error={errors.opening_balance}
        >
          <Input
            id="a-opening"
            inputMode="decimal"
            value={opening}
            onChange={(e) => setOpening(e.target.value)}
          />
        </Field>
        <Field label="As of" htmlFor="a-date" error={errors.opening_date}>
          <Input
            id="a-date"
            type="date"
            value={openingDate}
            onChange={(e) => setOpeningDate(e.target.value)}
          />
        </Field>
        <div className="md:col-span-3">
          <Field label="Notes" htmlFor="a-notes" hint="Optional" error={errors.notes}>
            <Textarea
              id="a-notes"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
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
        <Button type="submit" disabled={pending || !name.trim()}>
          {pending ? "Saving…" : initial ? "Save account" : "Add account"}
        </Button>
      </div>
    </form>
  );
}
