"use client";

import { useState, type FormEvent, type ReactNode } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useFinanceReference } from "@/components/finance/use-finance-reference";
import { Button } from "@/components/ui/button";
import { Field, Input, Select } from "@/components/ui/field";
import { Segmented } from "@/components/ui/segmented";
import {
  accountingApi,
  type LedgerOptions,
  type LedgerSettings,
  type PostAs,
} from "@/lib/api/accounting";
import { useResource } from "@/lib/use-resource";

const SYNC = [
  { value: "on", label: "On" },
  { value: "off", label: "Off" },
] as const;

const POST_AS = [
  { value: "draft", label: "Drafts" },
  { value: "approved", label: "Approved" },
] as const satisfies readonly { value: PostAs; label: string }[];

interface Props {
  orgId: string;
  provider: string;
  settings: LedgerSettings;
  onSaved: () => Promise<void>;
}

/** Which accounts records land on, how they arrive, and whether syncing runs. */
export function LedgerSettingsForm({ orgId, provider, settings, onSaved }: Props) {
  const options = useResource(() => accountingApi.options(orgId), `ledger-options:${orgId}`);
  const reference = useFinanceReference();
  const [values, setValues] = useState<LedgerSettings>(settings);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);

  const set = <K extends keyof LedgerSettings>(key: K, value: LedgerSettings[K]) =>
    setValues((v) => ({ ...v, [key]: value }));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      await accountingApi.saveSettings(orgId, values);
      await onSaved();
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  if (!options.data) {
    return options.error ? (
      <ApiErrorAlert error={options.error} />
    ) : (
      <p className="text-[12px] text-muted">Reading accounts from {provider}…</p>
    );
  }
  const revenue = options.data.accounts.filter((a) => a.revenue);
  const expense = options.data.accounts.filter((a) => a.expense);

  return (
    <form
      onSubmit={submit}
      className="flex flex-col gap-5 border-l-2 border-line-strong pl-5"
      aria-label={`${provider} settings`}
    >
      <div className="grid gap-5 sm:grid-cols-2">
        <Choice label="Syncing" hint="Off until the accounts below are right.">
          <Segmented
            label="Syncing"
            options={SYNC}
            value={values.enabled ? "on" : "off"}
            onChange={(v) => set("enabled", v === "on")}
          />
        </Choice>
        <Choice
          label={`Arrive in ${provider} as`}
          hint={
            values.post_as === "draft"
              ? `Your accountant approves them in ${provider}.`
              : "Posted to the books straight away."
          }
        >
          <Segmented
            label="Post as"
            options={POST_AS}
            value={values.post_as}
            onChange={(v) => set("post_as", v)}
          />
        </Choice>
        <Field
          label="Sales account"
          htmlFor="ledger-sales"
          hint="Invoices are recorded on this account."
        >
          <Select
            id="ledger-sales"
            value={values.sales_account ?? ""}
            onChange={(e) => set("sales_account", e.target.value || null)}
          >
            <option value="">Choose…</option>
            {revenue.map((a) => (
              <option key={a.code} value={a.code}>
                {a.code} · {a.name}
              </option>
            ))}
          </Select>
        </Field>
        <Field
          label="Expense account"
          htmlFor="ledger-expense"
          hint="Expenses go here unless their category has its own account."
        >
          <Select
            id="ledger-expense"
            value={values.expense_account ?? ""}
            onChange={(e) => set("expense_account", e.target.value || null)}
          >
            <option value="">Choose…</option>
            {expense.map((a) => (
              <option key={a.code} value={a.code}>
                {a.code} · {a.name}
              </option>
            ))}
          </Select>
        </Field>
        <Field
          label="Send records dated from"
          htmlFor="ledger-from"
          hint={`Older records are left alone, so history already in ${provider} isn't duplicated.`}
        >
          <Input
            id="ledger-from"
            type="date"
            value={values.sync_from ?? ""}
            onChange={(e) => set("sync_from", e.target.value || null)}
          />
        </Field>
        <TaxRates options={options.data} provider={provider} />
      </div>

      {reference && (
        <details className="text-[12px]">
          <summary className="cursor-pointer select-none text-muted hover:text-fg">
            Accounts by expense category
          </summary>
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            {reference.expense_categories.map((category) => (
              <Field key={category} label={category} htmlFor={`cat-${category}`}>
                <Select
                  id={`cat-${category}`}
                  value={values.category_accounts[category] ?? ""}
                  onChange={(e) =>
                    set("category_accounts", {
                      ...values.category_accounts,
                      [category]: e.target.value,
                    })
                  }
                >
                  <option value="">Expense account (default)</option>
                  {expense.map((a) => (
                    <option key={a.code} value={a.code}>
                      {a.code} · {a.name}
                    </option>
                  ))}
                </Select>
              </Field>
            ))}
          </div>
        </details>
      )}

      <ApiErrorAlert error={error} />
      <div>
        <Button type="submit" disabled={pending}>
          {pending ? "Saving…" : "Save settings"}
        </Button>
      </div>
    </form>
  );
}

/** A label and hint around a control that is not a single input (a Segmented). */
function Choice({ label, hint, children }: { label: string; hint: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-2">
      <span className="text-[11px] uppercase tracking-[0.16em] text-muted">{label}</span>
      <div className="self-start">{children}</div>
      <span className="text-[12px] text-faint">{hint}</span>
    </div>
  );
}

/** Lines keep their own tax rate; this shows which rates the books can take. */
function TaxRates({ options, provider }: { options: LedgerOptions; provider: string }) {
  const percent = (r: string) => `${Number(r)}%`;
  const sales = [
    ...new Set(options.tax_rates.filter((r) => r.revenue).map((r) => percent(r.rate))),
  ];
  const costs = [
    ...new Set(options.tax_rates.filter((r) => r.expense).map((r) => percent(r.rate))),
  ];
  return (
    <div className="flex flex-col gap-2 text-[12px]">
      <span className="text-[11px] uppercase tracking-[0.18em] text-muted">Tax rates</span>
      <p className="leading-relaxed text-muted">
        Each line&apos;s tax rate is matched to a {provider} rate with the same percentage. Sales:{" "}
        <span className="text-fg">{sales.join(", ") || "none"}</span>. Purchases:{" "}
        <span className="text-fg">{costs.join(", ") || "none"}</span>. A line with another rate
        waits until the rate is added in {provider}.
      </p>
    </div>
  );
}
