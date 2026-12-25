/**
 * Payroll: monthly salary and TDS (backend D-051). Owners and admins only.
 * Every payslip records whether TDS was held that month: HELD, NIL (none
 * due) or NOT_HELD (due, but not deducted, with a reason).
 */

import { apiFetch, apiUrl } from "./client";

export type PayrollStatus = "DRAFT" | "APPROVED" | "PAID";
export type TdsMode = "AUTO" | "CUSTOM" | "SKIP";
export type TdsStatus = "HELD" | "NIL" | "NOT_HELD";

export const TDS_STATUS_LABEL: Record<TdsStatus, string> = {
  HELD: "TDS held",
  NIL: "No TDS due",
  NOT_HELD: "TDS not held",
};

export interface PayAddition {
  label: string;
  amount: string;
}

export interface PayrollRun {
  id: string;
  version: number;
  status: PayrollStatus;
  month: string;
  month_label: string;
  tax_year: number;
  employee_count: number;
  total_gross: string;
  total_tds: string;
  total_net: string;
  currency: string;
  tds_due_date: string;
  approved_at: string | null;
  approved_by: string | null;
  salary_expense_id: string | null;
  tds_expense_id: string | null;
  paid_at: string | null;
  payment_reference: string | null;
  challan_bsr_code: string | null;
  challan_serial: string | null;
  challan_date: string | null;
  challan_amount: string | null;
  challan_recorded_at: string | null;
  note: string | null;
  created_at: string;
}

export interface Payslip {
  id: string;
  version: number;
  run_id: string;
  month: string;
  employee_id: string;
  employee_code: string;
  employee_name: string;
  designation: string | null;
  monthly_gross: string;
  days_in_month: number;
  employed_days: number;
  unpaid_days: string;
  paid_days: string;
  basic: string;
  hra: string;
  special: string;
  additions: PayAddition[];
  gross: string;
  tds_computed: string;
  tds_mode: TdsMode;
  tds_reason: string | null;
  tds: string;
  tds_status: TdsStatus;
  net: string;
  ytd_gross: string;
  ytd_tds: string;
  projected_annual_gross: string;
  projected_annual_tax: string;
  months_left: number;
  tax_table: string;
  email_status: "PENDING" | "SENT" | "FAILED" | null;
  email_error: string | null;
  emailed_at: string | null;
}

export interface Skipped {
  employee_id: string;
  employee_code: string;
  name: string;
  reason: string;
}

export interface RunDetail {
  run: PayrollRun;
  payslips: Payslip[];
  skipped: Skipped[];
  salary_paid: boolean;
  tds_paid: boolean;
}

export interface PayslipInput {
  version: number;
  unpaid_days: string;
  additions: PayAddition[];
  tds_mode: TdsMode;
  tds_amount?: string;
  tds_reason?: string;
}

export interface RegisterRow {
  month: string;
  month_label: string;
  payslip_id: string;
  employee_id: string;
  employee_code: string;
  employee_name: string;
  pan: string | null;
  gross: string;
  tds_computed: string;
  tds: string;
  tds_status: TdsStatus;
  tds_reason: string | null;
  challan_bsr_code: string | null;
  challan_serial: string | null;
  challan_date: string | null;
}

export interface RegisterEmployee {
  employee_id: string;
  employee_code: string;
  employee_name: string;
  pan: string | null;
  gross: string;
  tds: string;
  months_held: number;
  months_not_held: number;
  months_nil: number;
}

export interface TdsRegister {
  tax_year: number;
  label: string;
  currency: string;
  total_gross: string;
  total_tds: string;
  total_deposited: string;
  rows: RegisterRow[];
  employees: RegisterEmployee[];
}

export interface Opening {
  employee_id: string;
  version: number;
  opening_tax_year: number | null;
  opening_gross: string | null;
  opening_tds: string | null;
}

const runs = (orgId: string) => `/organizations/${orgId}/payroll`;

export const payrollApi = {
  list: (orgId: string) => apiFetch<PayrollRun[]>(runs(orgId)),
  create: (orgId: string, month: string) =>
    apiFetch<RunDetail>(runs(orgId), { method: "POST", json: { month } }),
  get: (orgId: string, id: string) => apiFetch<RunDetail>(`${runs(orgId)}/${id}`),
  remove: (orgId: string, id: string, version: number) =>
    apiFetch<void>(`${runs(orgId)}/${id}?version=${version}`, { method: "DELETE" }),
  refresh: (orgId: string, id: string, version: number) =>
    apiFetch<RunDetail>(`${runs(orgId)}/${id}/refresh`, { method: "POST", json: { version } }),
  editPayslip: (orgId: string, id: string, payslipId: string, input: PayslipInput) =>
    apiFetch<RunDetail>(`${runs(orgId)}/${id}/payslips/${payslipId}`, {
      method: "PATCH",
      json: input,
    }),
  approve: (orgId: string, id: string, input: { version: number; note?: string }) =>
    apiFetch<RunDetail>(`${runs(orgId)}/${id}/approve`, { method: "POST", json: input }),
  pay: (
    orgId: string,
    id: string,
    input: { version: number; account_id?: string; payment_date?: string; reference?: string },
  ) => apiFetch<RunDetail>(`${runs(orgId)}/${id}/pay`, { method: "POST", json: input }),
  challan: (
    orgId: string,
    id: string,
    input: {
      version: number;
      bsr_code: string;
      challan_serial: string;
      deposit_date: string;
      amount: string;
      account_id?: string;
    },
  ) => apiFetch<RunDetail>(`${runs(orgId)}/${id}/challan`, { method: "POST", json: input }),
  payslipUrl: (orgId: string, payslipId: string) =>
    apiUrl(`${runs(orgId)}/payslips/${payslipId}/pdf`),
  resend: (orgId: string, payslipId: string) =>
    apiFetch<Payslip>(`${runs(orgId)}/payslips/${payslipId}/resend`, { method: "POST" }),
  register: (orgId: string, taxYear?: number) =>
    apiFetch<TdsRegister>(`${runs(orgId)}/register${taxYear ? `?tax_year=${taxYear}` : ""}`),
  setOpening: (
    orgId: string,
    employeeId: string,
    input: { version: number; tax_year: number; gross: string; tds: string },
  ) => apiFetch<Opening>(`${runs(orgId)}/opening/${employeeId}`, { method: "PUT", json: input }),
};

/** "2026-04" for a date, in local time. */
export function monthOf(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

/** April to March: January 2027 is in tax year 2026. */
export function taxYearOf(month: string): number {
  const [y, m] = month.split("-").map(Number);
  return m >= 4 ? y : y - 1;
}

export function nextMonth(month: string): string {
  const [y, m] = month.split("-").map(Number);
  return m === 12 ? `${y + 1}-01` : `${y}-${String(m + 1).padStart(2, "0")}`;
}

export function monthLabel(month: string): string {
  const [y, m] = month.split("-").map(Number);
  return new Date(y, m - 1, 1).toLocaleDateString("en-IN", { month: "long", year: "numeric" });
}
