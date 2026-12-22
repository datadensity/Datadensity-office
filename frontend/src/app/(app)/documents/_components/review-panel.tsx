import Link from "next/link";
import { Panel } from "@/components/ui/panel";
import type { RecordRef, Review, Severity } from "@/lib/api/documents";
import { cn } from "@/lib/cn";

const ORDER: Severity[] = ["error", "warning", "review"];

const MARK: Record<Severity, { label: string; className: string }> = {
  error: { label: "Problem", className: "border-l-negative" },
  warning: { label: "Decide", className: "border-l-accent" },
  review: { label: "Check", className: "border-l-line-strong" },
};

const REASON: Record<string, string> = {
  same_number: "same number",
  same_reference: "same bill number",
  same_date_and_amount: "same date and amount",
};

function hrefFor(ref: RecordRef): string {
  return ref.entity === "document" ? `/documents/${ref.id}` : `/${ref.entity}s/${ref.id}`;
}

/** The backend's checks: arithmetic, identities, duplicates, AI uncertainty. */
export function ReviewPanel({ review }: { review: Review }) {
  const issues = [...review.issues].sort(
    (a, b) => ORDER.indexOf(a.severity) - ORDER.indexOf(b.severity),
  );
  const contact = review.vendor ?? review.customer;
  return (
    <Panel
      title="Checks"
      action={
        <span className="text-[11px] text-faint">
          {issues.length ? `${issues.length} to look at` : "All clear"}
        </span>
      }
    >
      <div className="flex flex-col gap-4 text-[13px]">
        {issues.length === 0 && (
          <p className="text-muted">
            The totals add up, the {review.customer ? "customer" : "vendor"} is known and nothing
            looks like a duplicate.
          </p>
        )}
        {issues.length > 0 && (
          <ul className="flex flex-col gap-2">
            {issues.map((issue, i) => (
              <li
                key={`${issue.code}-${issue.field}-${i}`}
                className={cn("border border-line border-l-2 px-3 py-2", MARK[issue.severity].className)}
              >
                <span className="mr-3 text-[10px] uppercase tracking-[0.16em] text-faint">
                  {MARK[issue.severity].label}
                </span>
                <span className="text-fg">{issue.message}</span>
              </li>
            ))}
          </ul>
        )}
        {contact?.exact && (
          <p className="text-muted">
            Matched to{" "}
            <Link
              href={`/contacts/${review.vendor ? "vendors" : "customers"}/${contact.id}`}
              className="text-fg underline underline-offset-4 hover:text-accent"
            >
              {contact.name}
            </Link>{" "}
            by {contact.reasons.join(", ").replace("tax_id", "tax id")}.
          </p>
        )}
        {review.duplicates.length > 0 && (
          <div className="flex flex-col gap-2">
            <span className="text-[11px] uppercase tracking-[0.16em] text-muted">
              Possibly already recorded
            </span>
            <ul className="flex flex-col border border-line">
              {review.duplicates.map((d) => (
                <li
                  key={`${d.entity}-${d.id}`}
                  className="flex items-center justify-between gap-4 border-b border-line px-3 py-2 last:border-b-0"
                >
                  <Link href={hrefFor(d)} className="text-fg hover:text-accent hover:underline">
                    {d.entity} · {d.label}
                  </Link>
                  <span className="text-[12px] text-faint">
                    {d.reasons.map((r) => REASON[r] ?? r).join(", ")}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </Panel>
  );
}
