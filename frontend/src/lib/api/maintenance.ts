/** Data safety (backend app/api/routes/maintenance.py): backups, integrity, background work. */
import { apiFetch } from "./client";

export interface Backup {
  id: string;
  name: string;
  kind: "MANUAL" | "AUTOMATIC";
  url: string | null;
  download_url: string;
  created_at: string;
}

export interface Backups {
  automatic: boolean;
  /** The live spreadsheet as an .xlsx file. */
  download_url: string | null;
  backups: Backup[];
}

export interface Restored {
  state: string;
  spreadsheet_url: string | null;
  previous_backup: Backup;
  accounting_paused: boolean;
}

export interface IntegrityIssue {
  tab: string;
  row: number | null;
  record_id: string | null;
  problem: string;
}

export interface Integrity {
  checked_at: string | null;
  issue_count: number;
  issues: IntegrityIssue[];
  error: string | null;
}

export interface JobSummary {
  status: "ok" | "behind";
  waiting: number;
  running: number;
  failed_recently: number;
  oldest_waiting_seconds: number | null;
}

export interface FailedJob {
  id: string;
  kind: string;
  label: string;
  attempts: number;
  error: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface Jobs {
  summary: JobSummary;
  failed: FailedJob[];
}

const base = (orgId: string) => `/organizations/${orgId}`;

export const maintenanceApi = {
  backups: (orgId: string) => apiFetch<Backups>(`${base(orgId)}/backups`),
  backUpNow: (orgId: string) => apiFetch<Backup>(`${base(orgId)}/backups`, { method: "POST" }),
  restore: (orgId: string, backupId: string) =>
    apiFetch<Restored>(`${base(orgId)}/backups/${backupId}/restore`, { method: "POST" }),
  integrity: (orgId: string) => apiFetch<Integrity>(`${base(orgId)}/integrity`),
  checkNow: (orgId: string) => apiFetch<Integrity>(`${base(orgId)}/integrity`, { method: "POST" }),
  jobs: (orgId: string) => apiFetch<Jobs>(`${base(orgId)}/jobs`),
  retry: (orgId: string, jobId: string) =>
    apiFetch<{ status: string }>(`${base(orgId)}/jobs/${jobId}/retry`, { method: "POST" }),
};
