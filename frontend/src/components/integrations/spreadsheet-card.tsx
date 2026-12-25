"use client";

import { useCallback, useEffect, useState } from "react";
import { useSession } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonClass } from "@/components/ui/button";
import { ApiError } from "@/lib/api/client";
import { googleConnectUrl } from "@/lib/api/integrations";
import { canManage } from "@/lib/api/organizations";
import {
  checkSpreadsheetIntegrity,
  getSpreadsheetStatus,
  provisionSpreadsheet,
  type IntegrityReport,
  type SpreadsheetState,
  type SpreadsheetStatus,
} from "@/lib/api/spreadsheet";

type Tone = "neutral" | "accent" | "positive" | "negative";

const STATES: Record<SpreadsheetState, { label: string; tone: Tone; hint: string }> = {
  not_provisioned: {
    label: "Not created",
    tone: "accent",
    hint: "Datadensity office will create a folder and a spreadsheet in the owner's Google Drive.",
  },
  owner_not_connected: {
    label: "Waiting for Drive",
    tone: "neutral",
    hint: "The organisation owner needs to connect Google Drive before the spreadsheet can be created.",
  },
  missing: {
    label: "Missing",
    tone: "negative",
    hint: "The spreadsheet was deleted or moved to the bin. Restore it in Drive, or create a new one.",
  },
  inaccessible: {
    label: "No access",
    tone: "negative",
    hint: "The spreadsheet exists but Datadensity office can no longer open it. The owner should reconnect Google Drive.",
  },
  needs_repair: {
    label: "Needs repair",
    tone: "accent",
    hint: "Some tabs or columns are missing or out of date. A repair fixes this without touching your data.",
  },
  conflict: {
    label: "Needs attention",
    tone: "negative",
    hint: "Some changes in the spreadsheet can't be fixed automatically. Undo them in Google Sheets, then check again.",
  },
  ready: {
    label: "Ready",
    tone: "positive",
    hint: "Every tab and column is in place.",
  },
};

const ACTIONS: Partial<Record<SpreadsheetState, string>> = {
  not_provisioned: "Create spreadsheet",
  missing: "Create new spreadsheet",
  needs_repair: "Repair spreadsheet",
  conflict: "Repair what's possible",
};

function errorMessage(err: unknown): string {
  if (err instanceof ApiError && err.body.code === "google_reauth_required") {
    return "Google access for this organisation has expired or was revoked. The owner needs to reconnect Google Drive.";
  }
  return err instanceof Error ? err.message : "Something went wrong.";
}

interface SpreadsheetCardProps {
  /** Frontend path Google should send the owner back to when reconnecting. */
  returnTo: string;
}

/** The organisation's finance spreadsheet: health, create/repair and integrity check. */
export function SpreadsheetCard({ returnTo }: SpreadsheetCardProps) {
  const { organization, refresh } = useSession();
  const [status, setStatus] = useState<SpreadsheetStatus | null>(null);
  const [report, setReport] = useState<IntegrityReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reauth, setReauth] = useState(false);
  const [pending, setPending] = useState<"provision" | "check" | null>(null);

  const orgId = organization?.id;
  const isManager = organization ? canManage(organization.role) : false;
  const isOwner = organization?.role === "OWNER";

  const fail = useCallback((err: unknown) => {
    setReauth(err instanceof ApiError && err.body.code === "google_reauth_required");
    setError(errorMessage(err));
  }, []);

  const load = useCallback(async () => {
    if (!orgId) return;
    try {
      setStatus(await getSpreadsheetStatus(orgId));
      setError(null);
    } catch (err) {
      fail(err);
    }
  }, [orgId, fail]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  async function handleProvision() {
    if (!orgId) return;
    setPending("provision");
    setError(null);
    try {
      setStatus(await provisionSpreadsheet(orgId));
      setReport(null);
      await refresh(); // the organisation now carries spreadsheet_url
    } catch (err) {
      fail(err);
    } finally {
      setPending(null);
    }
  }

  async function handleCheck() {
    if (!orgId) return;
    setPending("check");
    setError(null);
    try {
      setReport(await checkSpreadsheetIntegrity(orgId));
    } catch (err) {
      fail(err);
    } finally {
      setPending(null);
    }
  }

  const meta = status ? STATES[status.state] : null;
  const action = status ? ACTIONS[status.state] : undefined;
  const needsReconnect =
    reauth || status?.state === "owner_not_connected" || status?.state === "inaccessible";

  return (
    <div className="flex flex-col gap-5">
      {error && <Alert tone="negative">{error}</Alert>}

      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-col gap-1.5">
          <div className="flex items-center gap-3">
            <span className="text-fg">Finance spreadsheet</span>
            {meta && <Badge tone={meta.tone}>{meta.label}</Badge>}
          </div>
          <span className="max-w-lg text-[12px] leading-relaxed text-muted">
            {meta?.hint ?? "Checking the spreadsheet…"}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {status?.spreadsheet_url && status.state !== "missing" && (
            <a
              href={status.spreadsheet_url}
              target="_blank"
              rel="noreferrer"
              className={buttonClass("secondary")}
            >
              Open in Sheets ↗
            </a>
          )}
          {needsReconnect && isOwner && (
            <a href={googleConnectUrl(returnTo)} className={buttonClass("primary")}>
              {status?.state === "owner_not_connected" ? "Connect Google Drive" : "Reconnect"}
            </a>
          )}
          {action && isManager && !needsReconnect && (
            <Button onClick={() => void handleProvision()} disabled={pending !== null}>
              {pending === "provision" ? "Working…" : action}
            </Button>
          )}
        </div>
      </div>

      {status && (status.issues.length > 0 || status.blocking.length > 0) && (
        <ul className="flex flex-col border border-line text-[12px]">
          {status.blocking.map((b) => (
            <li key={`b-${b}`} className="flex gap-3 border-b border-line px-4 py-2.5 last:border-0">
              <span className="text-negative">Blocking</span>
              <span className="text-fg">{b}</span>
            </li>
          ))}
          {status.issues.map((i) => (
            <li key={`i-${i}`} className="flex gap-3 border-b border-line px-4 py-2.5 last:border-0">
              <span className="text-accent">Fixable</span>
              <span className="text-muted">{i}</span>
            </li>
          ))}
        </ul>
      )}

      {status && !isManager && action && (
        <p className="text-[12px] text-faint">Only owners and admins can change the spreadsheet.</p>
      )}

      {report && <IntegrityResult report={report} />}

      <div className="flex flex-wrap items-center justify-between gap-4 border-t border-line pt-4">
        <p className="max-w-lg text-[12px] leading-relaxed text-faint">
          {status?.folder_url ? (
            <>
              Documents live in the{" "}
              <a
                href={status.folder_url}
                target="_blank"
                rel="noreferrer"
                className="underline decoration-line-strong underline-offset-4 hover:text-fg"
              >
                Datadensity office folder
              </a>
              . Edit rows in Sheets if you need to; Datadensity office notices manual changes.
            </>
          ) : (
            "One tab per record type. You can read and edit it in Google Sheets at any time."
          )}
        </p>
        {status?.state === "ready" && (
          <Button
            variant="ghost"
            onClick={() => void handleCheck()}
            disabled={pending !== null}
          >
            {pending === "check" ? "Checking…" : "Run integrity check"}
          </Button>
        )}
      </div>
    </div>
  );
}

function IntegrityResult({ report }: { report: IntegrityReport }) {
  const rows = report.tabs.reduce((n, t) => n + t.rows, 0);
  const flagged = report.tabs.filter((t) => t.issues.length > 0);

  if (report.ok) {
    return (
      <Alert tone="positive">
        Integrity check passed: {rows} {rows === 1 ? "row" : "rows"} across {report.tabs.length}{" "}
        tabs, no problems found.
      </Alert>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <Alert tone="negative">
        Integrity check found problems in {flagged.length}{" "}
        {flagged.length === 1 ? "tab" : "tabs"}.
      </Alert>
      <table className="w-full border border-line text-left text-[12px]">
        <thead className="text-[10px] uppercase tracking-[0.14em] text-faint">
          <tr className="border-b border-line">
            <th className="px-4 py-2 font-normal">Tab</th>
            <th className="px-4 py-2 font-normal">Row</th>
            <th className="px-4 py-2 font-normal">Problem</th>
          </tr>
        </thead>
        <tbody>
          {flagged.flatMap((t) =>
            t.issues.map((i) => (
              <tr key={`${t.tab}-${i.row}-${i.problem}`} className="border-b border-line last:border-0">
                <td className="px-4 py-2 text-muted">{t.tab}</td>
                <td className="px-4 py-2 tabular-nums text-muted">{i.row}</td>
                <td className="px-4 py-2 text-fg">{i.problem}</td>
              </tr>
            )),
          )}
        </tbody>
      </table>
      {flagged.some((t) => t.truncated) && (
        <p className="text-[12px] text-faint">Only the first problems per tab are listed.</p>
      )}
    </div>
  );
}
