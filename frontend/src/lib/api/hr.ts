/**
 * Employees and onboarding (backend D-048). Only owners and admins reach the
 * employee calls; the join calls are public and the one-time token in the
 * path is the credential.
 */

import { ApiError, apiFetch, apiUrl } from "./client";
import { fieldErrors } from "./errors";

export type EmployeeStatus = "INVITED" | "ACTIVE" | "EXITED";
export type ExitReason = "RESIGNED" | "TERMINATED" | "CONTRACT_ENDED" | "RETIRED" | "OTHER";

export const EXIT_REASONS: readonly { value: ExitReason; label: string }[] = [
  { value: "RESIGNED", label: "Resigned" },
  { value: "TERMINATED", label: "Let go by the company" },
  { value: "CONTRACT_ENDED", label: "Contract ended" },
  { value: "RETIRED", label: "Retired" },
  { value: "OTHER", label: "Other" },
];
export type Gender = "FEMALE" | "MALE" | "OTHER";
export type WelcomeStatus = "PENDING" | "SENT" | "FAILED";
export type FileKind = "photo" | "aadhaar_front" | "aadhaar_back" | "pan";

export const GENDERS: readonly { value: Gender; label: string }[] = [
  { value: "FEMALE", label: "Female" },
  { value: "MALE", label: "Male" },
  { value: "OTHER", label: "Other" },
];

export const BLOOD_GROUPS = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"] as const;

export const FILE_LABEL: Record<FileKind, string> = {
  photo: "Photo",
  aadhaar_front: "Aadhaar (front)",
  aadhaar_back: "Aadhaar (back)",
  pan: "PAN card",
};

export interface Employee {
  id: string;
  version: number;
  status: EmployeeStatus;
  employee_code: string;
  name: string;
  designation: string;
  department: string | null;
  joining_date: string | null;
  /** Set by owners and admins (D-050). */
  monthly_gross: string | null;
  email: string | null;
  phone: string | null;
  date_of_birth: string | null;
  gender: Gender | null;
  blood_group: string | null;
  father_or_spouse_name: string | null;
  current_address: string | null;
  permanent_address: string | null;
  emergency_contact_name: string | null;
  emergency_contact_relation: string | null;
  emergency_contact_phone: string | null;
  pan: string | null;
  aadhaar_last4: string | null;
  bank_account_name: string | null;
  bank_account_number: string | null;
  bank_ifsc: string | null;
  /** The uploaded documents that exist. */
  files: FileKind[];
  onboarded_at: string | null;
  policies_accepted_at: string | null;
  policies_version: string | null;
  welcome_status: WelcomeStatus | null;
  welcome_sent_at: string | null;
  welcome_error: string | null;
  notes: string | null;
  /** While an unused onboarding link is valid. */
  link_expires_at: string | null;
  /** Invited, and the last link ran out (or there is none): make a new one. */
  link_expired: boolean;
  portal_ready: boolean;
  /** Too many wrong PINs: a PIN reset link unlocks it. */
  portal_locked_until: string | null;
  // Offboarding (D-050): "leaving" while ACTIVE with a last working day.
  exit_reason: ExitReason | null;
  resignation_date: string | null;
  last_working_day: string | null;
  exit_note: string | null;
  exit_recorded_at: string | null;
  exited_at: string | null;
  relieving_status: WelcomeStatus | null;
  relieving_sent_at: string | null;
  relieving_error: string | null;
  portal_access_ends_at: string | null;
  /** Salary and TDS earlier in a tax year, before Datadensity office ran payroll (D-051). */
  opening_tax_year: number | null;
  opening_gross: string | null;
  opening_tds: string | null;
  created_at: string;
  updated_at: string;
}

export interface OnboardingLink {
  url: string;
  expires_at: string;
  /** The link was emailed to this address (D-053). */
  emailed_to?: string | null;
  /** Why it wasn't emailed; the link is still there to copy. */
  email_error?: string | null;
}

export interface EmployeeCreateInput {
  name: string;
  designation: string;
  department?: string;
  joining_date?: string;
  monthly_gross?: string;
  /** Where the onboarding link is emailed (required when adding, D-053). */
  email?: string;
}

export interface ExitInput {
  version: number;
  reason: ExitReason;
  last_working_day: string;
  resignation_date?: string;
  note?: string;
}

/** Everything a manager may correct. Empty strings clear a field. */
export interface EmployeeUpdateInput extends EmployeeCreateInput {
  version: number;
  email?: string;
  phone?: string;
  date_of_birth?: string;
  gender?: Gender;
  blood_group?: string;
  father_or_spouse_name?: string;
  current_address?: string;
  permanent_address?: string;
  emergency_contact_name?: string;
  emergency_contact_relation?: string;
  emergency_contact_phone?: string;
  pan?: string;
  bank_account_name?: string;
  bank_account_number?: string;
  bank_ifsc?: string;
  notes?: string;
}

export interface HrProfile {
  policies: string | null;
  signatory_name: string | null;
  signatory_title: string | null;
  /** Payslip components (D-051); null: the defaults (50 and 20). */
  basic_percent: number | null;
  hra_percent: number | null;
}

export interface HrSettings {
  profile: HrProfile;
  /** What new employees see: the saved text, or the starting template. */
  policies: string;
  policies_version: string;
  uses_default_policies: boolean;
  signatory_name: string;
  signatory_title: string;
  /** In effect: Basic and HRA as a share of the month's pay; Special is the rest. */
  basic_percent: number;
  hra_percent: number;
}

const base = (orgId: string) => `/organizations/${orgId}`;
const employee = (orgId: string, id: string) => `${base(orgId)}/employees/${id}`;

export const hrApi = {
  employees: (orgId: string) => apiFetch<Employee[]>(`${base(orgId)}/employees`),
  employee: (orgId: string, id: string) => apiFetch<Employee>(employee(orgId, id)),
  create: (orgId: string, input: EmployeeCreateInput, key: string) =>
    apiFetch<{ employee: Employee; link: OnboardingLink }>(`${base(orgId)}/employees`, {
      method: "POST",
      json: input,
      headers: { "Idempotency-Key": key },
    }),
  update: (orgId: string, id: string, input: EmployeeUpdateInput) =>
    apiFetch<Employee>(employee(orgId, id), { method: "PUT", json: input }),
  newLink: (orgId: string, id: string) =>
    apiFetch<OnboardingLink>(`${employee(orgId, id)}/link`, { method: "POST" }),
  pinResetLink: (orgId: string, id: string) =>
    apiFetch<OnboardingLink>(`${employee(orgId, id)}/pin-reset`, { method: "POST" }),
  resendWelcome: (orgId: string, id: string) =>
    apiFetch<Employee>(`${employee(orgId, id)}/welcome`, { method: "POST" }),
  settings: (orgId: string) => apiFetch<HrSettings>(`${base(orgId)}/hr/settings`),
  saveSettings: (orgId: string, profile: HrProfile) =>
    apiFetch<HrSettings>(`${base(orgId)}/hr/settings`, { method: "PUT", json: profile }),

  /** For <img>/<iframe>: the browser sends the session cookie (same site). */
  fileUrl: (orgId: string, id: string, kind: FileKind) =>
    apiUrl(`${employee(orgId, id)}/files/${kind}`),
  idCardUrl: (orgId: string, id: string, download = false) =>
    apiUrl(`${employee(orgId, id)}/id-card`, download ? { download: "true" } : undefined),
  joiningLetterUrl: (orgId: string, id: string) => apiUrl(`${employee(orgId, id)}/joining-letter`),

  // Offboarding (D-050)
  recordExit: (orgId: string, id: string, input: ExitInput) =>
    apiFetch<Employee>(`${employee(orgId, id)}/exit`, { method: "POST", json: input }),
  cancelExit: (orgId: string, id: string, version: number) =>
    apiFetch<Employee>(`${employee(orgId, id)}/exit/cancel`, {
      method: "POST",
      json: { version },
    }),
  resendRelieving: (orgId: string, id: string) =>
    apiFetch<Employee>(`${employee(orgId, id)}/relieving`, { method: "POST" }),
  relievingLetterUrl: (orgId: string, id: string) =>
    apiUrl(`${employee(orgId, id)}/relieving-letter`),
};

// --- The public onboarding form ------------------------------------------------------

export interface OnboardingInfo {
  organization: string;
  name: string;
  designation: string;
  department: string | null;
  joining_date: string | null;
  expires_at: string;
  policies: string;
  policies_version: string;
  email: string | null;
}

export interface OnboardingInput {
  email: string;
  phone: string;
  date_of_birth: string;
  gender: Gender;
  blood_group?: string;
  father_or_spouse_name?: string;
  current_address: string;
  /** Leave out when it is the same as the current address. */
  permanent_address?: string;
  emergency_contact_name: string;
  emergency_contact_relation: string;
  emergency_contact_phone: string;
  pan: string;
  aadhaar_number: string;
  bank_account_name?: string;
  bank_account_number?: string;
  bank_ifsc?: string;
  pin: string;
  consent: boolean;
  accept_policies: boolean;
  policies_version: string;
}

export type OnboardingFiles = Partial<Record<FileKind, File>>;

export const joinApi = {
  open: (token: string) => apiFetch<OnboardingInfo>(`/join/${encodeURIComponent(token)}`),
  submit: (token: string, input: OnboardingInput, files: OnboardingFiles) => {
    const form = new FormData();
    form.set("data", JSON.stringify(input));
    for (const [kind, file] of Object.entries(files)) if (file) form.set(kind, file);
    return apiFetch<{ employee_code: string; email: string }>(
      `/join/${encodeURIComponent(token)}`,
      { method: "POST", form },
    );
  },
};

/**
 * Field messages from an HR 422, keyed by field name: business rules send
 * details.fields ({field: message}; "form" for the whole form), request-shape
 * errors send details.errors (see fieldErrors).
 */
export function hrFieldErrors(error: unknown): Record<string, string> {
  if (!(error instanceof ApiError) || error.status !== 422) return {};
  const fields = (error.body.details.fields ?? {}) as Record<string, string>;
  return { ...fieldErrors(error), ...fields };
}

// --- Reimbursements (D-049) --------------------------------------------------------------

export type ClaimStatus = "SUBMITTED" | "APPROVED" | "REJECTED" | "PAID" | "WITHDRAWN";

export const CLAIM_STATUS_LABEL: Record<ClaimStatus, string> = {
  SUBMITTED: "Waiting",
  APPROVED: "Approved",
  REJECTED: "Rejected",
  PAID: "Paid",
  WITHDRAWN: "Withdrawn",
};

/** What employees choose from (backend REIMBURSEMENT_CATEGORIES). */
export const CLAIM_CATEGORIES = [
  "Travel",
  "Local conveyance",
  "Fuel",
  "Accommodation",
  "Meals",
  "Client meeting",
  "Telephone and internet",
  "Office supplies",
  "Training",
  "Other",
] as const;

/** A claim as its employee sees it. */
export interface Claim {
  id: string;
  version: number;
  status: ClaimStatus;
  claim_number: string;
  expense_date: string;
  category: string;
  description: string;
  amount: string;
  currency: string;
  has_receipt: boolean;
  no_receipt_reason: string | null;
  submitted_at: string;
  decided_at: string | null;
  decision_note: string | null;
  paid_at: string | null;
  payment_reference: string | null;
}

/** A claim as an owner or admin sees it. */
export interface Reimbursement extends Claim {
  employee_id: string;
  employee_code: string;
  employee_name: string;
  decided_by: string | null;
  expense_id: string | null;
  /** The expense category it is (or will be) booked under. */
  expense_category: string;
}

const claims = (orgId: string) => `${base(orgId)}/reimbursements`;

export const reimbursementsApi = {
  list: (orgId: string, status?: ClaimStatus) =>
    apiFetch<Reimbursement[]>(`${claims(orgId)}${status ? `?status=${status}` : ""}`),
  get: (orgId: string, id: string) => apiFetch<Reimbursement>(`${claims(orgId)}/${id}`),
  receiptUrl: (orgId: string, id: string) => apiUrl(`${claims(orgId)}/${id}/receipt`),
  approve: (
    orgId: string,
    id: string,
    input: { version: number; note?: string; expense_category?: string },
  ) => apiFetch<Reimbursement>(`${claims(orgId)}/${id}/approve`, { method: "POST", json: input }),
  reject: (orgId: string, id: string, input: { version: number; note: string }) =>
    apiFetch<Reimbursement>(`${claims(orgId)}/${id}/reject`, { method: "POST", json: input }),
  pay: (
    orgId: string,
    id: string,
    input: { version: number; account_id?: string; payment_date?: string; reference?: string },
  ) => apiFetch<Reimbursement>(`${claims(orgId)}/${id}/pay`, { method: "POST", json: input }),
};
