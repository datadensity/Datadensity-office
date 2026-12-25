/**
 * The employee portal (backend D-049). Its session cookie is scoped to the
 * API's /portal path, so it never reaches the rest of the app's API.
 */

import { apiFetch, apiUrl } from "./client";
import type { Claim } from "./hr";

export interface PortalMe {
  organization: string;
  employee_code: string;
  name: string;
  designation: string;
  department: string | null;
  joining_date: string | null;
  email: string | null;
  phone: string | null;
  /** Where reimbursements are paid. */
  bank_account_last4: string | null;
  currency: string;
  /** Set by HR (D-050). */
  monthly_gross: string | null;
  /** Set once an exit is recorded. */
  last_working_day: string | null;
  /** Past the last working day: the portal is read-only. */
  has_left: boolean;
  /** The last day they can sign in, after an exit. */
  portal_until: string | null;
  has_relieving_letter: boolean;
}

export interface ClaimInput {
  expense_date: string;
  category: string;
  description: string;
  amount: string;
  no_receipt_reason?: string;
}

export interface PinResetInfo {
  organization: string;
  name: string;
  employee_code: string;
}

const P = "/portal";

/** A paid payslip as its employee sees it (D-051). */
export interface PortalPayslip {
  id: string;
  month: string;
  month_label: string;
  gross: string;
  tds: string;
  tds_status: "HELD" | "NIL" | "NOT_HELD";
  net: string;
}

export const portalApi = {
  payslips: () => apiFetch<PortalPayslip[]>(`${P}/payslips`),
  payslipUrl: (id: string) => apiUrl(`${P}/payslips/${id}/pdf`),
  signIn: (code: string, pin: string) =>
    apiFetch<{ expires_at: string }>(`${P}/session`, { method: "POST", json: { code, pin } }),
  signOut: () => apiFetch<null>(`${P}/session`, { method: "DELETE" }),
  me: () => apiFetch<PortalMe>(`${P}/me`),
  changePin: (current_pin: string, new_pin: string) =>
    apiFetch<null>(`${P}/pin`, { method: "POST", json: { current_pin, new_pin } }),
  idCardUrl: (download = false) =>
    apiUrl(`${P}/id-card`, download ? { download: "true" } : undefined),
  joiningLetterUrl: () => apiUrl(`${P}/joining-letter`),
  relievingLetterUrl: () => apiUrl(`${P}/relieving-letter`),

  claims: () => apiFetch<Claim[]>(`${P}/reimbursements`),
  claim: (input: ClaimInput, receipt: File | null, key: string) => {
    const form = new FormData();
    form.set("data", JSON.stringify(input));
    if (receipt) form.set("receipt", receipt);
    return apiFetch<Claim>(`${P}/reimbursements`, {
      method: "POST",
      form,
      headers: { "Idempotency-Key": key },
    });
  },
  withdraw: (id: string, version: number) =>
    apiFetch<Claim>(`${P}/reimbursements/${id}/withdraw`, { method: "POST", json: { version } }),
  receiptUrl: (id: string) => apiUrl(`${P}/reimbursements/${id}/receipt`),

  resetInfo: (token: string) =>
    apiFetch<PinResetInfo>(`${P}/pin-reset/${encodeURIComponent(token)}`),
  resetPin: (token: string, pin: string) =>
    apiFetch<PinResetInfo>(`${P}/pin-reset/${encodeURIComponent(token)}`, {
      method: "POST",
      json: { pin },
    }),
};
