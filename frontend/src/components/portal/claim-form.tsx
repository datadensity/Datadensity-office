"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { CLAIM_CATEGORIES, hrFieldErrors } from "@/lib/api/hr";
import { portalApi, type PortalMe } from "@/lib/api/portal";
import { shrinkImage } from "@/lib/images";
import { todayIso } from "@/lib/money";
import { PortalProblem } from "./portal-problem";

const MAX_RECEIPT_BYTES = 5 * 1024 * 1024;

const LABELS: Record<string, string> = {
  expense_date: "Date spent",
  category: "Category",
  description: "What it was for",
  amount: "Amount",
  receipt: "Receipt",
  no_receipt_reason: "Why there is no receipt",
};

export function ClaimForm({ me }: { me: PortalMe }) {
  const router = useRouter();
  const [date, setDate] = useState(todayIso());
  const [category, setCategory] = useState<string>("");
  const [description, setDescription] = useState("");
  const [amount, setAmount] = useState("");
  const [receipt, setReceipt] = useState<File | null>(null);
  const [receiptError, setReceiptError] = useState<string | undefined>();
  const [noReceipt, setNoReceipt] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  // One key per form, so a retry after a dropped connection can't file the claim twice.
  const key = useRef(crypto.randomUUID());
  const top = useRef<HTMLDivElement>(null);

  const server = hrFieldErrors(error);
  const errors: Record<string, string | undefined> = { ...server };
  if (receiptError) errors.receipt = receiptError;

  async function pick(file: File | undefined) {
    setReceiptError(undefined);
    setReceipt(null);
    if (!file) return;
    const ready = await shrinkImage(file);
    if (ready.size > MAX_RECEIPT_BYTES) {
      setReceiptError("At most 5 MB. Take a smaller photo or scan.");
      return;
    }
    setReceipt(ready);
  }

  const ready =
    date &&
    category &&
    description.trim().length >= 5 &&
    Number(amount) > 0 &&
    (noReceipt ? reason.trim().length >= 10 : receipt !== null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      await portalApi.claim(
        {
          expense_date: date,
          category,
          description: description.trim(),
          amount: amount.trim(),
          no_receipt_reason: noReceipt ? reason.trim() : undefined,
        },
        noReceipt ? null : receipt,
        key.current,
      );
      router.push("/portal");
    } catch (err) {
      setError(err);
      top.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    } finally {
      setPending(false);
    }
  }

  if (me.has_left) {
    return (
      <div className="flex flex-col gap-6">
        <Link href="/portal" className="text-[12px] text-muted hover:text-fg">
          ← Back
        </Link>
        <Alert>
          Your last working day has passed, so new claims can’t be made here. Contact HR for
          anything still to be claimed.
        </Alert>
      </div>
    );
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-8">
      <div ref={top} className="flex scroll-mt-6 flex-col gap-3">
        <Link href="/portal" className="text-[12px] text-muted hover:text-fg">
          ← Back
        </Link>
        <h1 className="text-2xl text-fg">New expense claim</h1>
        <p className="text-[14px] leading-relaxed text-muted">
          For money you spent on work. HR checks it, and once approved it is paid to your bank
          account{me.bank_account_last4 && ` ending ${me.bank_account_last4}`}.
        </p>
      </div>

      <PortalProblem error={error} issues={server} labels={LABELS} />

      <div className="grid gap-5 md:grid-cols-2">
        <Field label={LABELS.expense_date} htmlFor="c-date" error={errors.expense_date}>
          <Input
            id="c-date"
            type="date"
            value={date}
            max={todayIso()}
            onChange={(e) => setDate(e.target.value)}
            required
          />
        </Field>
        <Field label={LABELS.category} htmlFor="c-category" error={errors.category}>
          <Select
            id="c-category"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            required
          >
            <option value="" disabled>
              Choose…
            </option>
            {CLAIM_CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </Select>
        </Field>
      </div>

      <Field
        label={LABELS.description}
        htmlFor="c-description"
        hint="For example: Cab to the client office in Noida and back"
        error={errors.description}
      >
        <Textarea
          id="c-description"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          maxLength={500}
          required
        />
      </Field>

      <Field
        label={`${LABELS.amount} (${me.currency})`}
        htmlFor="c-amount"
        error={errors.amount}
      >
        <Input
          id="c-amount"
          inputMode="decimal"
          value={amount}
          onChange={(e) => setAmount(e.target.value.replace(/[^\d.]/g, ""))}
          placeholder="0.00"
          className="font-mono md:max-w-56"
          required
        />
      </Field>

      <div className="flex flex-col gap-4 border border-line bg-surface p-5">
        {!noReceipt ? (
          <Field
            label={LABELS.receipt}
            htmlFor="c-receipt"
            hint="A photo or PDF of the bill. JPG, PNG or PDF, at most 5 MB."
            error={errors.receipt}
          >
            <input
              id="c-receipt"
              type="file"
              accept="image/jpeg,image/png,application/pdf"
              onChange={(e) => void pick(e.target.files?.[0])}
              className="text-[13px] text-muted file:mr-4 file:h-9 file:cursor-pointer file:border file:border-line-strong file:bg-ink file:px-4 file:text-fg hover:file:border-fg"
            />
          </Field>
        ) : (
          <Field
            label={LABELS.no_receipt_reason}
            htmlFor="c-reason"
            hint="For example: Auto-rickshaw fare paid in cash, no bill given"
            error={errors.no_receipt_reason}
          >
            <Textarea
              id="c-reason"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              maxLength={500}
            />
          </Field>
        )}
        <label className="flex items-center gap-3 text-[13px] text-muted">
          <input
            type="checkbox"
            checked={noReceipt}
            onChange={(e) => setNoReceipt(e.target.checked)}
            className="h-4 w-4 accent-[var(--color-accent)]"
          />
          I don’t have a receipt
        </label>
      </div>

      <div className="flex items-center gap-3">
        <Button type="submit" disabled={pending || !ready}>
          {pending ? "Sending…" : "Send for approval"}
        </Button>
        <Link href="/portal" className="text-[13px] text-muted hover:text-fg">
          Cancel
        </Link>
      </div>
    </form>
  );
}
