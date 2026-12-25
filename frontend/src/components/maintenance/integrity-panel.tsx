"use client";

import { useState } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Panel } from "@/components/ui/panel";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { maintenanceApi } from "@/lib/api/maintenance";
import { formatDateTime, formatRelative } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

const SHOWN = 50;

/** The daily check of the spreadsheet: rows on their own, and records against each other. */
export function IntegrityPanel() {
  const org = useOrganization();
  const report = useResource(() => maintenanceApi.integrity(org.id), org.id);
  const [error, setError] = useState<unknown>(null);
  const [checking, setChecking] = useState(false);

  async function checkNow() {
    setChecking(true);
    setError(null);
    try {
      report.set(await maintenanceApi.checkNow(org.id));
    } catch (err) {
      setError(err);
    } finally {
      setChecking(false);
    }
  }

  const r = report.data;
  return (
    <Panel
      title="Spreadsheet check"
      action={
        <Button variant="ghost" disabled={checking} onClick={() => void checkNow()}>
          {checking ? "Checking…" : "Check now"}
        </Button>
      }
    >
      <div className="flex flex-col gap-4 text-[13px]">
        <ApiErrorAlert error={error ?? report.error} />
        {r && !r.checked_at && (
          <p className="text-muted">Not checked yet. Datadensity office checks every day.</p>
        )}
        {r?.checked_at && (
          <p className="flex items-center gap-2">
            <span className={r.issue_count ? "text-negative" : "text-positive"}>■</span>
            <span className="text-fg">
              {r.issue_count === 0
                ? "No problems found"
                : `${r.issue_count} ${r.issue_count === 1 ? "problem" : "problems"} found`}
            </span>
            <span className="text-muted" title={formatDateTime(r.checked_at)}>
              · checked {formatRelative(r.checked_at)}
            </span>
          </p>
        )}
        {r?.error && <Alert tone="negative">The check could not finish: {r.error}</Alert>}
        {r && r.issues.length > 0 && (
          <>
            <Table>
              <thead>
                <tr>
                  <Th>Tab</Th>
                  <Th align="right">Row</Th>
                  <Th>Problem</Th>
                </tr>
              </thead>
              <tbody>
                {r.issues.slice(0, SHOWN).map((issue, i) => (
                  <Tr key={`${issue.tab}-${issue.row}-${issue.record_id}-${i}`}>
                    <Td>{issue.tab}</Td>
                    <Td align="right">{issue.row ?? "—"}</Td>
                    <Td>{issue.problem}</Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
            <p className="text-[12px] text-faint">
              Rows changed by hand in Google Sheets are the usual cause. Fix them there, or restore
              a backup from before the change.
              {r.issue_count > SHOWN && ` The first ${SHOWN} are shown.`}
            </p>
          </>
        )}
      </div>
    </Panel>
  );
}
