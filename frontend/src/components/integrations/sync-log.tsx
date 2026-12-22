"use client";

import Link from "next/link";
import { useState } from "react";
import { SyncBadge } from "@/components/accounting/sync-badge";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { accountingApi, type SyncEntity, type SyncRecord } from "@/lib/api/accounting";
import { formatDateTime, formatRelative } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

const FILTERS = [
  { value: "all", label: "All" },
  { value: "FAILED", label: "Failed" },
] as const;

const HREF: Record<SyncEntity, (id: string) => string> = {
  invoice: (id) => `/invoices/${id}`,
  expense: (id) => `/expenses/${id}`,
  customer: (id) => `/contacts/customers/${id}`,
  vendor: (id) => `/contacts/vendors/${id}`,
};

interface SyncLogProps {
  orgId: string;
  provider: string;
  canRetry: boolean;
  /** Changes when the panel above queued a sync or saved settings. */
  refreshKey: number;
}

/** The AccountingSync tab: what went to the books, what didn't and why. */
export function SyncLog({ orgId, provider, canRetry, refreshKey }: SyncLogProps) {
  const [show, setShow] = useState<"all" | "FAILED">("all");
  const records = useResource(
    () => accountingApi.records(orgId, show === "all" ? {} : { status: show }),
    JSON.stringify([orgId, show, refreshKey]),
  );
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState<string | null>(null);

  async function retry(row: SyncRecord) {
    setPending(row.id);
    setError(null);
    try {
      await accountingApi.retry(orgId, row.id);
      await records.reload();
    } catch (err) {
      setError(err);
    } finally {
      setPending(null);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <Segmented label="Sync log" options={FILTERS} value={show} onChange={setShow} />
        <p className="text-[12px] text-faint">
          Kept in the AccountingSync tab of your spreadsheet.
        </p>
      </div>
      <ApiErrorAlert error={error ?? records.error} />
      {records.data?.length === 0 ? (
        <p className="text-[13px] text-muted">
          {show === "all"
            ? `Nothing sent yet. Approved invoices and expenses appear here once they reach ${provider}.`
            : "Nothing failed."}
        </p>
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Record</Th>
              <Th>Status</Th>
              <Th>In {provider}</Th>
              <Th>Last change</Th>
              <Th>
                <span className="sr-only">Actions</span>
              </Th>
            </tr>
          </thead>
          <tbody>
            {records.data?.map((r) => {
              const note = r.last_error ?? r.history[0]?.note;
              const linkable = !r.label.startsWith("Unspecified vendor");
              return (
                <Tr key={r.id}>
                  <Td>
                    <div className="flex flex-col gap-1">
                      {linkable ? (
                        <Link
                          href={HREF[r.entity](r.entity_id)}
                          className="text-fg underline-offset-4 hover:text-accent hover:underline"
                        >
                          {r.label}
                        </Link>
                      ) : (
                        <span className="text-fg">{r.label}</span>
                      )}
                      {note && (
                        <span
                          className={
                            r.sync_status === "FAILED"
                              ? "text-[12px] text-negative"
                              : "text-[12px] text-muted"
                          }
                        >
                          {note}
                        </span>
                      )}
                    </div>
                  </Td>
                  <Td>
                    <SyncBadge status={r.sync_status} />
                  </Td>
                  <Td className="text-muted">
                    {r.external_number ?? (r.external_ref ? "■" : "—")}
                  </Td>
                  <Td className="whitespace-nowrap text-muted">
                    <span title={formatDateTime(r.updated_at)}>{formatRelative(r.updated_at)}</span>
                  </Td>
                  <Td align="right">
                    {canRetry && r.sync_status === "FAILED" && (
                      <Button
                        variant="secondary"
                        disabled={pending === r.id}
                        onClick={() => void retry(r)}
                      >
                        Retry
                      </Button>
                    )}
                  </Td>
                </Tr>
              );
            })}
            {!records.data && !records.error && (
              <Tr>
                <Td colSpan={5} className="text-muted">
                  Loading…
                </Td>
              </Tr>
            )}
          </tbody>
        </Table>
      )}
    </div>
  );
}
