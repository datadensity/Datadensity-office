import { apiFetch } from "./client";

export type Role = "OWNER" | "ADMIN" | "MEMBER";
/** Who approves (backend/app/approvals/policy.py). */
export type Approvers = "OWNERS" | "MANAGERS";

export interface Organization {
  id: string;
  name: string;
  base_currency: string;
  timezone: string;
  role: Role;
  spreadsheet_url: string | null;
  approvers: Approvers;
  /** Off: a second person must approve what someone submits. */
  self_approval: boolean;
  /** Weekly copy of the spreadsheet in Drive. */
  automatic_backups: boolean;
  /** Printed on invoice PDFs. */
  invoice_profile: InvoiceProfile;
  version: number;
  created_at: string;
}

/** What invoices show about the organisation; every field optional (backend app/finance/invoice_profile.py). */
export interface InvoiceProfile {
  legal_name: string | null;
  address: string | null;
  gstin: string | null;
  email: string | null;
  phone: string | null;
  bank_name: string | null;
  account_name: string | null;
  account_number: string | null;
  ifsc: string | null;
  upi_id: string | null;
  terms: string | null;
}

export interface Member {
  user_id: string;
  email: string;
  name: string | null;
  role: Role;
  joined_at: string;
}

export interface OrganizationInput {
  name: string;
  base_currency: string;
  timezone: string;
}

export interface Invitation {
  id: string;
  email: string;
  role: Role;
  created_at: string;
  expires_at: string;
}

export interface ApprovalPolicyInput {
  approvers?: Approvers;
  self_approval?: boolean;
}

export interface DataSafetyInput {
  automatic_backups?: boolean;
}

export interface InvoiceProfileInput {
  /** Replaces the whole profile; empty strings clear a field. */
  invoice_profile?: Partial<Record<keyof InvoiceProfile, string>>;
}

export const canManage = (role: Role) => role === "OWNER" || role === "ADMIN";

/** Mirrors the backend's `may_approve`; the server decides regardless. */
export const canApprove = (org: Pick<Organization, "role" | "approvers">) =>
  org.role === "OWNER" || (org.role === "ADMIN" && org.approvers === "MANAGERS");

export const createOrganization = (input: OrganizationInput) =>
  apiFetch<Organization>("/organizations", { method: "POST", json: input });

/** `version` is the one you read; a stale version is rejected with 409. */
export const updateOrganization = (
  id: string,
  changes: Partial<OrganizationInput> &
    ApprovalPolicyInput &
    DataSafetyInput &
    InvoiceProfileInput & { version: number },
) => apiFetch<Organization>(`/organizations/${id}`, { method: "PATCH", json: changes });

export const listMembers = (id: string) => apiFetch<Member[]>(`/organizations/${id}/members`);

const org = (id: string) => `/organizations/${id}`;

/** The owner only. */
export const changeMemberRole = (id: string, userId: string, role: "ADMIN" | "MEMBER") =>
  apiFetch<Member>(`${org(id)}/members/${userId}`, { method: "PATCH", json: { role } });

export const removeMember = (id: string, userId: string) =>
  apiFetch<null>(`${org(id)}/members/${userId}`, { method: "DELETE" });

export const listInvitations = (id: string) => apiFetch<Invitation[]>(`${org(id)}/invitations`);

export const invite = (id: string, email: string, role: "ADMIN" | "MEMBER") =>
  apiFetch<Invitation>(`${org(id)}/invitations`, { method: "POST", json: { email, role } });

export const revokeInvitation = (id: string, invitationId: string) =>
  apiFetch<null>(`${org(id)}/invitations/${invitationId}`, { method: "DELETE" });
