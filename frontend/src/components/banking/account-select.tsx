"use client";

import Link from "next/link";
import { Field, Select } from "@/components/ui/field";
import { KIND_LABEL, type BankAccount } from "@/lib/api/banking";
import { formatMoney } from "@/lib/money";

interface AccountSelectProps {
  id: string;
  label: string;
  accounts: BankAccount[] | null;
  value: string;
  onChange: (id: string) => void;
  /** Only accounts in this currency can take the payment. */
  currency?: string;
  error?: string;
  disabled?: boolean;
}

/** Pick a bank or cash account; shows each one's balance. */
export function AccountSelect({
  id,
  label,
  accounts,
  value,
  onChange,
  currency,
  error,
  disabled,
}: AccountSelectProps) {
  const usable = (accounts ?? []).filter((a) => !currency || a.currency === currency);
  if (accounts && usable.length === 0) {
    return (
      <Field label={label} htmlFor={id}>
        <p id={id} className="text-[13px] text-muted">
          No {currency ? `${currency} ` : ""}account yet.{" "}
          <Link href="/banking/accounts/new" className="text-accent hover:underline">
            Add one
          </Link>
        </p>
      </Field>
    );
  }
  return (
    <Field label={label} htmlFor={id} error={error}>
      <Select
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled || !accounts}
      >
        {!accounts && <option value="">Loading…</option>}
        {usable.map((a) => (
          <option key={a.id} value={a.id}>
            {a.name} · {KIND_LABEL[a.kind]} · {formatMoney(a.balance, a.currency)}
            {a.is_default ? " · default" : ""}
          </option>
        ))}
      </Select>
    </Field>
  );
}
