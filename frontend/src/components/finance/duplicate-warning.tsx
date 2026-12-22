import Link from "next/link";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api/client";
import { errorCode } from "@/lib/api/errors";
import { formatDate } from "@/lib/locale";
import { formatMoney } from "@/lib/money";

const REASONS: Record<string, string> = {
  tax_id: "same tax ID",
  email: "same email",
  name: "same name",
  same_reference: "same bill number",
  same_date_and_amount: "same date and amount",
};

interface Match {
  id: string;
  name?: string;
  expense_date?: string;
  total?: string;
  currency?: string;
  reference?: string | null;
  reasons: string[];
}

export function isPossibleDuplicate(error: unknown): boolean {
  return errorCode(error) === "possible_duplicate";
}

interface DuplicateWarningProps {
  error: unknown;
  /** Where each match opens, e.g. (id) => `/contacts/customers/${id}`. */
  hrefFor: (id: string) => string;
  onConfirm: () => void;
  pending?: boolean;
}

/** Shown when the server thinks a record already exists. The person decides. */
export function DuplicateWarning({ error, hrefFor, onConfirm, pending }: DuplicateWarningProps) {
  if (!(error instanceof ApiError)) return null;
  const matches = (error.body.details.matches ?? []) as Match[];
  return (
    <div className="flex flex-col gap-4 border border-line border-l-2 border-l-accent bg-surface px-5 py-4">
      <p className="text-[13px] text-fg">{error.message}</p>
      <ul className="flex flex-col divide-y divide-line border-y border-line text-[13px]">
        {matches.map((m) => (
          <li key={m.id} className="flex flex-wrap items-center justify-between gap-3 py-2.5">
            <Link
              href={hrefFor(m.id)}
              target="_blank"
              className="underline decoration-line-strong underline-offset-4 hover:text-accent"
            >
              {m.name ??
                [
                  m.expense_date && formatDate(m.expense_date),
                  m.total && m.currency && formatMoney(m.total, m.currency),
                  m.reference,
                ]
                  .filter(Boolean)
                  .join(" · ")}
            </Link>
            <span className="text-[12px] text-muted">
              {m.reasons.map((r) => REASONS[r] ?? r).join(", ")}
            </span>
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="secondary" onClick={onConfirm} disabled={pending}>
          {pending ? "Saving…" : "It's different — save anyway"}
        </Button>
        <span className="text-[12px] text-faint">Or open the existing record to use it instead.</span>
      </div>
    </div>
  );
}
