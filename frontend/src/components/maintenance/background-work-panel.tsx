"use client";

import { useState } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Panel } from "@/components/ui/panel";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { maintenanceApi, type FailedJob } from "@/lib/api/maintenance";
import { formatDateTime, formatRelative } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

/** Reading documents, processing messages, syncing: what is waiting and what failed. */
export function BackgroundWorkPanel() {
  const org = useOrganization();
  const jobs = useResource(() => maintenanceApi.jobs(org.id), org.id);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState<string | null>(null);

  async function retry(job: FailedJob) {
    setPending(job.id);
    setError(null);
    try {
      await maintenanceApi.retry(org.id, job.id);
      await jobs.reload();
    } catch (err) {
      setError(err);
    } finally {
      setPending(null);
    }
  }

  const s = jobs.data?.summary;
  const failed = jobs.data?.failed ?? [];
  return (
    <Panel
      title="Background work"
      action={
        <Button variant="ghost" disabled={jobs.loading} onClick={() => void jobs.reload()}>
          Refresh
        </Button>
      }
    >
      <div className="flex flex-col gap-4 text-[13px]">
        <ApiErrorAlert error={error ?? jobs.error} />
        {s?.status === "behind" && (
          <Alert tone="negative">
            Work is waiting longer than usual. Datadensity office&apos;s workers may be down; it will
            continue once they are back.
          </Alert>
        )}
        {s && (
          <dl className="grid grid-cols-3 gap-px border border-line bg-line">
            <Figure label="Waiting" value={s.waiting} />
            <Figure label="Running" value={s.running} />
            <Figure label="Failed today" value={s.failed_recently} alert={s.failed_recently > 0} />
          </dl>
        )}
        {failed.length === 0 ? (
          <p className="text-faint">
            {jobs.loading ? "Loading…" : "Nothing failed in the last 30 days."}
          </p>
        ) : (
          <Table>
            <thead>
              <tr>
                <Th>Failed</Th>
                <Th>When</Th>
                <Th align="right" />
              </tr>
            </thead>
            <tbody>
              {failed.map((job) => (
                <Tr key={job.id}>
                  <Td>
                    <div className="flex flex-col gap-1">
                      <span className="text-fg">{job.label}</span>
                      {job.error && (
                        <span className="text-[12px] text-negative" title={job.error}>
                          {job.error.length > 160 ? `${job.error.slice(0, 160)}…` : job.error}
                        </span>
                      )}
                    </div>
                  </Td>
                  <Td>
                    {job.finished_at && (
                      <span title={formatDateTime(job.finished_at)}>
                        {formatRelative(job.finished_at)}
                      </span>
                    )}
                  </Td>
                  <Td align="right">
                    <Button
                      variant="ghost"
                      disabled={pending !== null}
                      onClick={() => void retry(job)}
                    >
                      {pending === job.id ? "Retrying…" : "Retry"}
                    </Button>
                  </Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        )}
      </div>
    </Panel>
  );
}

function Figure({ label, value, alert }: { label: string; value: number; alert?: boolean }) {
  return (
    <div className="flex flex-col gap-1 bg-surface px-4 py-3">
      <dt className="text-[10px] uppercase tracking-[0.16em] text-muted">{label}</dt>
      <dd className={alert ? "text-[18px] text-negative" : "text-[18px] text-fg"}>{value}</dd>
    </div>
  );
}
