/**
 * Approval workflow (backend/app/api/routes/approvals.py, plan §7).
 * Requests are created by submitting a record; every decision names the
 * request version the person reviewed.
 */

import { apiFetch } from "./client";
import type { Expense, Invoice } from "./finance";

export type ApprovalStatus =
  | "RECEIVED"
  | "PROCESSING"
  | "PROPOSED"
  | "PENDING_APPROVAL"
  | "APPROVED"
  | "REJECTED"
  | "EXECUTING"
  | "EXECUTION_FAILED"
  | "COMPLETED"
  | "WITHDRAWN"
  | "SUPERSEDED";

export type ApprovalGroup = "open" | "approved" | "rejected" | "execution" | "closed" | "all";
export type ApprovalEntity = "invoice" | "expense";

export interface Approval {
  id: string;
  version: number;
  status: ApprovalStatus;
  operation: string;
  entity: ApprovalEntity;
  entity_id: string;
  entity_version: number;
  summary: string;
  counterparty: string | null;
  currency: string | null;
  total: string | null;
  proposed_by: string;
  submitted_at: string;
  decision: "APPROVED" | "REJECTED" | null;
  decided_by: string | null;
  decided_at: string | null;
  reason: string | null;
  executed_at: string | null;
  execution_error: string | null;
  attempts: number;
  source: string | null;
}

export interface ApprovalStep {
  at: string;
  actor: string;
  status: ApprovalStatus;
  note: string | null;
}

export interface ApprovalCheck {
  level: "warning" | "note";
  code: string;
  message: string;
}

export interface ApprovalSource {
  document_id: string;
  file_name: string;
  summary: string;
  uncertain_fields: string[];
  differences: string[];
  confidence: "high" | "medium" | "low";
}

export interface ApprovalDetail extends Approval {
  payload: Record<string, unknown>;
  history: ApprovalStep[];
  invoice: Invoice | null;
  expense: Expense | null;
  /** The record no longer matches what was reviewed. */
  changed: boolean;
  checks: ApprovalCheck[];
  missing: string[];
  document: ApprovalSource | null;
  allowed: {
    approve: boolean;
    reject: boolean;
    withdraw: boolean;
    retry: boolean;
    reason: string | null;
  };
}

const base = (orgId: string) => `/organizations/${orgId}/approvals`;

export const approvalsApi = {
  list: (orgId: string, params: { group?: ApprovalGroup; entity_id?: string } = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter((e): e is [string, string] => Boolean(e[1])),
    ).toString();
    return apiFetch<Approval[]>(`${base(orgId)}${query ? `?${query}` : ""}`);
  },
  get: (orgId: string, id: string) => apiFetch<ApprovalDetail>(`${base(orgId)}/${id}`),
  approve: (orgId: string, id: string, version: number, note?: string) =>
    apiFetch<ApprovalDetail>(`${base(orgId)}/${id}/approve`, {
      method: "POST",
      json: { version, note: note || null },
    }),
  reject: (orgId: string, id: string, version: number, reason: string) =>
    apiFetch<ApprovalDetail>(`${base(orgId)}/${id}/reject`, {
      method: "POST",
      json: { version, reason },
    }),
  withdraw: (orgId: string, id: string, version: number, reason?: string) =>
    apiFetch<ApprovalDetail>(`${base(orgId)}/${id}/withdraw`, {
      method: "POST",
      json: { version, reason: reason || null },
    }),
  retry: (orgId: string, id: string, version: number) =>
    apiFetch<ApprovalDetail>(`${base(orgId)}/${id}/retry`, { method: "POST", json: { version } }),
};

/** "user:ada@example.com" → "ada@example.com"; system actors get a name. */
export function actorName(actor: string | null): string {
  if (!actor) return "—";
  if (actor.startsWith("user:")) return actor.slice(5);
  return "Datadensity office";
}

export const recordHref = (a: Pick<Approval, "entity" | "entity_id">) =>
  `/${a.entity === "invoice" ? "invoices" : "expenses"}/${a.entity_id}`;
