"use client";

import { useState } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization, useSession } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Panel } from "@/components/ui/panel";
import { Segmented } from "@/components/ui/segmented";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { ApiError } from "@/lib/api/client";
import { maintenanceApi, type Backup, type Restored } from "@/lib/api/maintenance";
import { updateOrganization } from "@/lib/api/organizations";
import { formatDateTime, formatRelative } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

const WEEKLY = [
  { value: "on", label: "Weekly" },
  { value: "off", label: "Off" },
] as const;

const link = "text-accent underline-offset-4 hover:underline";

/** Copies of the finance spreadsheet in Drive; the owner can make one live again. */
export function BackupsPanel() {
  const org = useOrganization();
  const { refresh } = useSession();
  const owner = org.role === "OWNER";
  const backups = useResource(() => maintenanceApi.backups(org.id), org.id);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<Backup | null>(null);
  const [restored, setRestored] = useState<Restored | null>(null);
  const [made, setMade] = useState(false);

  async function run<T>(key: string, action: () => Promise<T>): Promise<T | null> {
    setBusy(key);
    setError(null);
    setMade(false);
    try {
      return await action();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) await refresh();
      setError(err);
      return null;
    } finally {
      setBusy(null);
    }
  }

  async function backUp() {
    if (await run("backup", () => maintenanceApi.backUpNow(org.id))) {
      setMade(true);
      await backups.reload();
    }
  }

  async function setWeekly(value: "on" | "off") {
    const done = await run("weekly", () =>
      updateOrganization(org.id, { automatic_backups: value === "on", version: org.version }),
    );
    if (done) await Promise.all([refresh(), backups.reload()]);
  }

  async function restore(backup: Backup) {
    const result = await run(backup.id, () => maintenanceApi.restore(org.id, backup.id));
    if (result) {
      setRestored(result);
      setConfirming(null);
      await Promise.all([refresh(), backups.reload()]);
    }
  }

  const list = backups.data?.backups ?? [];
  return (
    <Panel
      title="Backups"
      action={
        <Button variant="ghost" disabled={busy !== null} onClick={() => void backUp()}>
          {busy === "backup" ? "Backing up…" : "Back up now"}
        </Button>
      }
    >
      <div className="flex flex-col gap-5 text-[13px]">
        {made && (
          <Alert tone="positive">Backed up. The copy is in your LedgerPilot Drive folder.</Alert>
        )}
        {restored && (
          <Alert tone="positive">
            Restored. What was live before is kept as “{restored.previous_backup.name}”.
            {restored.accounting_paused &&
              " Accounting sync is paused: check what already reached your accounting software, then turn it on again in Integrations."}
          </Alert>
        )}
        <ApiErrorAlert error={error ?? backups.error} />

        <div className="flex flex-wrap items-center justify-between gap-4">
          <p className="max-w-md text-muted">
            Copies of your finance spreadsheet in your Google Drive. Weekly copies keep the newest
            eight; copies you make stay until you delete them.
          </p>
          <Segmented
            label="Automatic backups"
            options={WEEKLY}
            value={org.automatic_backups ? "on" : "off"}
            onChange={(v) => void setWeekly(v)}
          />
        </div>

        {list.length === 0 ? (
          <p className="text-faint">{backups.loading ? "Loading…" : "No backups yet."}</p>
        ) : (
          <Table>
            <thead>
              <tr>
                <Th>Backup</Th>
                <Th>Made</Th>
                <Th align="right">Actions</Th>
              </tr>
            </thead>
            <tbody>
              {list.map((b) => (
                <Tr key={b.id}>
                  <Td>
                    <div className="flex flex-col gap-1">
                      {b.url ? (
                        <a href={b.url} target="_blank" rel="noreferrer" className={link}>
                          {b.kind === "AUTOMATIC" ? "Weekly backup" : "Backup"}
                        </a>
                      ) : (
                        <span>Backup</span>
                      )}
                      <span className="text-[12px] text-faint">{b.name}</span>
                    </div>
                  </Td>
                  <Td>
                    <span title={formatDateTime(b.created_at)}>{formatRelative(b.created_at)}</span>
                  </Td>
                  <Td align="right">
                    <div className="flex justify-end gap-4">
                      <a href={b.download_url} className={link}>
                        Download
                      </a>
                      {owner && (
                        <button
                          type="button"
                          className="text-muted hover:text-accent"
                          onClick={() => setConfirming(b)}
                        >
                          Restore
                        </button>
                      )}
                    </div>
                  </Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        )}

        {confirming && (
          <div className="flex flex-col gap-3 border-l-2 border-negative pl-4">
            <p className="text-fg">
              Restore the backup from {formatDateTime(confirming.created_at)}?
            </p>
            <ul className="flex flex-col gap-1 text-[12px] text-muted">
              <li>■ Everything recorded since then leaves the live spreadsheet.</li>
              <li>■ The current spreadsheet is backed up first and kept, renamed “replaced”.</li>
              <li>■ Accounting sync pauses, so nothing is sent twice.</li>
            </ul>
            <div className="flex gap-3">
              <Button disabled={busy !== null} onClick={() => void restore(confirming)}>
                {busy === confirming.id ? "Restoring…" : "Restore this backup"}
              </Button>
              <Button variant="secondary" onClick={() => setConfirming(null)}>
                Cancel
              </Button>
            </div>
          </div>
        )}

        {backups.data?.download_url && (
          <p className="text-[12px] text-faint">
            For a copy outside Google,{" "}
            <a href={backups.data.download_url} className={link}>
              download the live spreadsheet
            </a>{" "}
            as an Excel file.
          </p>
        )}
      </div>
    </Panel>
  );
}
