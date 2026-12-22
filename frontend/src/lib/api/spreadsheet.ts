import { apiFetch } from "./client";

/** Mirrors SpreadsheetState in backend/app/services/spreadsheet_service.py. */
export type SpreadsheetState =
  | "not_provisioned"
  | "owner_not_connected"
  | "missing"
  | "inaccessible"
  | "needs_repair"
  | "conflict"
  | "ready";

export interface SpreadsheetStatus {
  state: SpreadsheetState;
  spreadsheet_url: string | null;
  folder_url: string | null;
  /** Problems a repair fixes automatically. */
  issues: string[];
  /** Problems that need a person (e.g. duplicate column names). */
  blocking: string[];
}

export interface RowIssue {
  row: number;
  record_id: string | null;
  problem: string;
}

export interface TabReport {
  tab: string;
  rows: number;
  issues: RowIssue[];
  truncated: boolean;
}

export interface IntegrityReport {
  ok: boolean;
  tabs: TabReport[];
}

const base = (orgId: string) => `/organizations/${orgId}/spreadsheet`;

export const getSpreadsheetStatus = (orgId: string) => apiFetch<SpreadsheetStatus>(base(orgId));

/** Creates the spreadsheet, or repairs it. Safe to repeat. Owners and admins only. */
export const provisionSpreadsheet = (orgId: string) =>
  apiFetch<SpreadsheetStatus>(base(orgId), { method: "POST" });

export const checkSpreadsheetIntegrity = (orgId: string) =>
  apiFetch<IntegrityReport>(`${base(orgId)}/integrity-check`, { method: "POST" });
