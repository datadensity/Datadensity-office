import { apiFetch, apiUrl } from "./client";

/** Accounting software (Phase 10): Xero first. */

export type PostAs = "draft" | "approved";
export type SyncStatus = "PENDING" | "SYNCED" | "FAILED" | "VOIDED";
export type SyncEntity = "customer" | "vendor" | "invoice" | "expense";

export interface LedgerSettings {
  enabled: boolean;
  sync_from: string | null;
  sales_account: string | null;
  expense_account: string | null;
  category_accounts: Record<string, string>;
  post_as: PostAs;
}

export interface AccountingConnection {
  provider: string;
  tenant_name: string;
  status: "ACTIVE" | "ERROR";
  settings: LedgerSettings;
  connected_at: string;
  last_sync_at: string | null;
  last_error: string | null;
}

export interface AccountingOverview {
  available: boolean;
  provider: string;
  can_manage: boolean;
  redirect_uri: string;
  connection: AccountingConnection | null;
}

export interface LedgerAccount {
  code: string;
  name: string;
  revenue: boolean;
  expense: boolean;
}

export interface TaxRate {
  code: string;
  name: string;
  rate: string;
  revenue: boolean;
  expense: boolean;
}

export interface LedgerOptions {
  accounts: LedgerAccount[];
  tax_rates: TaxRate[];
}

export interface SyncStep {
  at: string;
  status: SyncStatus;
  note: string | null;
}

export interface SyncRecord {
  id: string;
  version: number;
  provider: string;
  entity: SyncEntity;
  entity_id: string;
  label: string;
  external_ref: string | null;
  external_number: string | null;
  sync_status: SyncStatus;
  last_error: string | null;
  synced_at: string | null;
  attempts: number;
  updated_at: string;
  /** Newest first. */
  history: SyncStep[];
}

export const PROVIDER_LABEL: Record<string, string> = { xero: "Xero" };

const base = (orgId: string) => `/organizations/${orgId}/accounting`;

export const xeroConnectUrl = (orgId: string, next = "/integrations") =>
  apiUrl("/integrations/xero/connect", { organization_id: orgId, next });

export const accountingApi = {
  overview: (orgId: string) => apiFetch<AccountingOverview>(base(orgId)),
  options: (orgId: string) => apiFetch<LedgerOptions>(`${base(orgId)}/options`),
  saveSettings: (orgId: string, settings: LedgerSettings) =>
    apiFetch<AccountingConnection>(`${base(orgId)}/settings`, { method: "PUT", json: settings }),
  syncNow: (orgId: string) => apiFetch<unknown>(`${base(orgId)}/sync`, { method: "POST" }),
  disconnect: (orgId: string) => apiFetch<void>(base(orgId), { method: "DELETE" }),
  records: (orgId: string, params: { status?: SyncStatus; entity_id?: string } = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter((e): e is [string, string] => Boolean(e[1])),
    );
    return apiFetch<SyncRecord[]>(`${base(orgId)}/records${query.size ? `?${query}` : ""}`);
  },
  retry: (orgId: string, recordId: string) =>
    apiFetch<SyncRecord>(`${base(orgId)}/records/${recordId}/retry`, { method: "POST" }),
};
