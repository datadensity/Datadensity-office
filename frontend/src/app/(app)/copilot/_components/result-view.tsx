import Link from "next/link";
import { StatusBadge } from "@/components/finance/status-badge";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import type { ColumnKind, QueryResult } from "@/lib/api/copilot";
import { formatDate } from "@/lib/locale";
import { formatMoney } from "@/lib/money";

const STATUSES = new Set([
  "DRAFT",
  "PENDING_APPROVAL",
  "APPROVED",
  "SENT",
  "PARTIALLY_PAID",
  "PAID",
  "OVERDUE",
  "CANCELLED",
  "UNPAID",
]);

type Status = Parameters<typeof StatusBadge>[0]["status"];

function Cell({ kind, value, currency }: { kind: ColumnKind; value: string; currency: string }) {
  if (!value) return <span className="text-faint">—</span>;
  switch (kind) {
    case "money":
      return <span className="tabular-nums">{formatMoney(value, currency)}</span>;
    case "date":
      return <span className="tabular-nums">{formatDate(value)}</span>;
    case "status":
      return STATUSES.has(value) ? <StatusBadge status={value as Status} /> : <>{value}</>;
    default:
      return <>{value}</>;
  }
}

/** Figures and the records behind an answer, computed by the backend from the books. */
export function ResultView({ result }: { result: QueryResult }) {
  const period =
    result.period_to &&
    `${result.period_from ? formatDate(result.period_from) : "Beginning"} – ${formatDate(result.period_to)}`;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h3 className="text-[11px] uppercase tracking-[0.18em] text-muted">{result.title}</h3>
        {period && <span className="text-[12px] text-faint tabular-nums">{period}</span>}
      </div>

      {result.figures.length > 0 && (
        <dl className="grid grid-cols-2 border-l border-t border-line sm:grid-cols-4">
          {result.figures.map((f) => (
            <div
              key={`${f.label}-${f.currency}`}
              className="border-b border-r border-line px-4 py-3"
            >
              <dt className="text-[10px] uppercase tracking-[0.16em] text-faint">
                {f.label} · {f.currency}
              </dt>
              <dd className="mt-1 text-[17px] tabular-nums text-fg">
                {formatMoney(f.amount, f.currency)}
              </dd>
            </div>
          ))}
        </dl>
      )}

      {result.rows.length > 0 && (
        <Table>
          <thead>
            <tr>
              {result.columns.map((c) => (
                <Th
                  key={c.key}
                  align={c.kind === "money" || c.kind === "number" ? "right" : undefined}
                >
                  {c.label}
                </Th>
              ))}
            </tr>
          </thead>
          <tbody>
            {result.rows.map((row, i) => (
              <Tr key={row.href ?? i}>
                {result.columns.map((c, j) => {
                  const content = (
                    <Cell
                      kind={c.kind}
                      value={row.cells[c.key] ?? ""}
                      currency={row.cells.currency ?? ""}
                    />
                  );
                  return (
                    <Td
                      key={c.key}
                      align={c.kind === "money" || c.kind === "number" ? "right" : undefined}
                    >
                      {j === 0 && row.href?.startsWith("https://") ? (
                        <a
                          href={row.href}
                          target="_blank"
                          rel="noreferrer"
                          className="underline decoration-line-strong underline-offset-4 hover:text-accent"
                        >
                          {content}
                        </a>
                      ) : j === 0 && row.href ? (
                        <Link
                          href={row.href}
                          className="underline decoration-line-strong underline-offset-4 hover:text-accent"
                        >
                          {content}
                        </Link>
                      ) : (
                        content
                      )}
                    </Td>
                  );
                })}
              </Tr>
            ))}
          </tbody>
        </Table>
      )}

      {(result.truncated || result.notes.length > 0) && (
        <ul className="flex flex-col gap-1 text-[12px] text-faint">
          {result.truncated && (
            <li>
              Showing {result.rows.length} of {result.count}.
            </li>
          )}
          {result.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
