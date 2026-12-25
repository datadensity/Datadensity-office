/**
 * Finance API (backend/app/api/routes/{contacts,invoices,expenses,finance}.py).
 * Amounts are decimal strings ("1234.50"): never parse them into floats for maths.
 */
import type { AccountKind, Transaction } from "./banking";
import { apiFetch, apiUrl } from "./client";

export type Amount = string;

// --- Contacts ----------------------------------------------------------------------------

export type ContactKind = "customers" | "vendors";
export type ContactStatus = "ACTIVE" | "ARCHIVED";

interface ContactBase {
  id: string;
  version: number;
  status: ContactStatus;
  name: string;
  email: string | null;
  phone: string | null;
  tax_id: string | null;
  currency: string | null;
  payment_terms_days: number | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface Customer extends ContactBase {
  billing_address: string | null;
}

export interface Vendor extends ContactBase {
  address: string | null;
}

export type Contact = Customer | Vendor;

export interface ContactInput {
  name: string;
  email?: string;
  phone?: string;
  tax_id?: string;
  currency?: string;
  payment_terms_days?: number | null;
  notes?: string;
  billing_address?: string; // customers
  address?: string; // vendors
}

export interface ContactRef {
  id: string;
  name: string;
  status: ContactStatus;
}

// --- Lines -------------------------------------------------------------------------------

export interface LineInput {
  description: string;
  quantity: Amount;
  unit_price: Amount;
  tax_rate: Amount;
}

export interface Line extends LineInput {
  id: string;
  position: number;
  line_subtotal: Amount;
  line_tax: Amount;
  line_total: Amount;
}

// --- Invoices ----------------------------------------------------------------------------

export type InvoiceStatus =
  | "DRAFT"
  | "PENDING_APPROVAL"
  | "APPROVED"
  | "SENT"
  | "PARTIALLY_PAID"
  | "PAID"
  | "OVERDUE"
  | "CANCELLED";

export type InvoiceAction = "submit" | "approve" | "return_to_draft" | "mark_sent" | "cancel";

export interface Invoice {
  id: string;
  version: number;
  invoice_number: string;
  /** As displayed: OVERDUE is derived from the due date. */
  status: InvoiceStatus;
  stored_status: InvoiceStatus;
  customer_id: string;
  customer: ContactRef | null;
  issue_date: string;
  due_date: string;
  currency: string;
  subtotal: Amount;
  tax_total: Amount;
  total: Amount;
  amount_paid: Amount;
  balance_due: Amount;
  notes: string | null;
  /** The uploaded document this invoice was created from or linked to. */
  document_id: string | null;
  source: string | null;
  created_at: string;
  updated_at: string;
  /** Present on single-invoice responses only. */
  lines: Line[] | null;
  /** Payments into bank or cash accounts, oldest first, void ones included.
   * Single-invoice responses only; null while the spreadsheet predates banking. */
  receipts?: Transaction[] | null;
}

export interface PaymentInput {
  amount: Amount;
  version: number;
  account_id?: string;
  payment_date?: string;
  reference?: string;
}

export interface InvoiceInput {
  customer_id: string;
  invoice_number?: string;
  issue_date: string;
  due_date?: string;
  currency?: string;
  notes?: string;
  lines: LineInput[];
  /** On create only: the document it was read from (links both ways). */
  document_id?: string;
}

// --- Expenses ----------------------------------------------------------------------------

export type ExpenseStatus = "DRAFT" | "PENDING_APPROVAL" | "APPROVED" | "CANCELLED";
export type ExpenseAction = "submit" | "approve" | "return_to_draft" | "cancel";
export type PaymentStatus = "UNPAID" | "PAID";

export interface Expense {
  id: string;
  version: number;
  status: ExpenseStatus;
  vendor_id: string | null;
  vendor: ContactRef | null;
  expense_date: string;
  category: string;
  description: string | null;
  reference: string | null;
  currency: string;
  subtotal: Amount;
  tax_total: Amount;
  total: Amount;
  payment_status: PaymentStatus;
  document_id: string | null;
  source: string | null;
  created_at: string;
  updated_at: string;
  lines: Line[] | null;
  /** The posted payment from a bank or cash account, when paid. */
  payment?: Transaction | null;
}

export interface ExpenseInput {
  vendor_id?: string;
  expense_date: string;
  category: string;
  description?: string;
  reference?: string;
  currency?: string;
  payment_status: PaymentStatus;
  /** When paid: the account it was paid from (omit for the default account). */
  payment_account_id?: string;
  lines: LineInput[];
  /** On create only: the receipt or bill it was read from (links both ways). */
  document_id?: string;
}

// --- Overview and reference --------------------------------------------------------------

export interface CurrencyFigures {
  currency: string;
  /** Every invoice past approval (approved, sent, paid). */
  invoiced: Amount;
  /** Payments recorded against those invoices. */
  collected: Amount;
  receivable: Amount;
  overdue: Amount;
  expenses_this_month: Amount;
  unpaid_expenses: Amount;
}

export interface FinanceSummary {
  currencies: CurrencyFigures[];
  invoices: number;
  expenses: number;
  overdue_invoices: number;
  draft_invoices: number;
  invoices_awaiting_approval: number;
  expenses_awaiting_approval: number;
  customers: number;
  vendors: number;
}

/** Things waiting for a person; `inbox` = messages + documents. */
export interface Attention {
  approvals: number;
  messages: number;
  documents: number;
  inbox: number;
  /** Claims waiting for a decision; owners and admins only (D-049). */
  reimbursements?: number;
}

export type ActivityKind = "invoice" | "expense" | "approval" | "document" | "message";

export interface ActivityItem {
  at: string;
  kind: ActivityKind;
  id: string;
  title: string;
  detail: string;
  status: string | null;
  amount: Amount | null;
  currency: string | null;
}

export interface AccountBalance {
  id: string;
  name: string;
  kind: AccountKind;
  currency: string;
  balance: Amount;
  is_default: boolean;
}

export interface Overview {
  summary: FinanceSummary;
  attention: Attention;
  activity: ActivityItem[];
  /** Active bank and cash accounts; null while the spreadsheet predates banking. */
  accounts?: AccountBalance[] | null;
}

export interface FinanceReference {
  currencies: { code: string; minor_units: number }[];
  expense_categories: string[];
  default_payment_terms_days: number;
}

export interface CustomerHistory {
  customer: Customer;
  invoices: Invoice[];
  totals: { currency: string; invoiced: Amount; paid: Amount; outstanding: Amount }[];
}

export interface VendorHistory {
  vendor: Vendor;
  expenses: Expense[];
  totals: { currency: string; total: Amount; unpaid: Amount }[];
}

// --- Calls -------------------------------------------------------------------------------

const org = (orgId: string) => `/organizations/${orgId}`;

function query(params: Record<string, string | boolean | undefined | null>): string {
  const entries = Object.entries(params).filter(
    ([, v]) => v !== undefined && v !== null && v !== "",
  );
  return entries.length ? `?${new URLSearchParams(entries.map(([k, v]) => [k, String(v)]))}` : "";
}

/** One key per intended create (e.g. per form): retries return the first result. */
const idempotent = (key?: string) => (key ? { "Idempotency-Key": key } : undefined);

export const financeApi = {
  reference: () => apiFetch<FinanceReference>("/reference/finance"),
  summary: (orgId: string) => apiFetch<FinanceSummary>(`${org(orgId)}/finance/summary`),
  overview: (orgId: string) => apiFetch<Overview>(`${org(orgId)}/finance/overview`),
  attention: (orgId: string) => apiFetch<Attention>(`${org(orgId)}/finance/attention`),

  // Contacts (customers and vendors share endpoints)
  listContacts: <C extends Contact>(
    orgId: string,
    kind: ContactKind,
    params: { q?: string; include_archived?: boolean } = {},
  ) => apiFetch<C[]>(`${org(orgId)}/${kind}${query(params)}`),
  getContact: <C extends Contact>(orgId: string, kind: ContactKind, id: string) =>
    apiFetch<C>(`${org(orgId)}/${kind}/${id}`),
  createContact: <C extends Contact>(
    orgId: string,
    kind: ContactKind,
    input: ContactInput,
    opts: { allowDuplicate?: boolean; key?: string } = {},
  ) =>
    apiFetch<C>(`${org(orgId)}/${kind}${query({ allow_duplicate: opts.allowDuplicate })}`, {
      method: "POST",
      json: input,
      headers: idempotent(opts.key),
    }),
  updateContact: <C extends Contact>(
    orgId: string,
    kind: ContactKind,
    id: string,
    input: ContactInput & { version: number },
    opts: { allowDuplicate?: boolean } = {},
  ) =>
    apiFetch<C>(`${org(orgId)}/${kind}/${id}${query({ allow_duplicate: opts.allowDuplicate })}`, {
      method: "PUT",
      json: input,
    }),
  setArchived: <C extends Contact>(
    orgId: string,
    kind: ContactKind,
    id: string,
    archived: boolean,
    version: number,
  ) =>
    apiFetch<C>(`${org(orgId)}/${kind}/${id}/${archived ? "archive" : "restore"}`, {
      method: "POST",
      json: { version },
    }),
  customerHistory: (orgId: string, id: string) =>
    apiFetch<CustomerHistory>(`${org(orgId)}/customers/${id}/history`),
  vendorHistory: (orgId: string, id: string) =>
    apiFetch<VendorHistory>(`${org(orgId)}/vendors/${id}/history`),

  // Invoices
  listInvoices: (
    orgId: string,
    params: { q?: string; status?: InvoiceStatus; customer_id?: string } = {},
  ) => apiFetch<Invoice[]>(`${org(orgId)}/invoices${query(params)}`),
  getInvoice: (orgId: string, id: string) => apiFetch<Invoice>(`${org(orgId)}/invoices/${id}`),
  /** A full-page download (the API answers with an attachment), not a fetch. */
  invoicePdfUrl: (orgId: string, id: string) => apiUrl(`${org(orgId)}/invoices/${id}/pdf`),
  createInvoice: (orgId: string, input: InvoiceInput, key?: string) =>
    apiFetch<Invoice>(`${org(orgId)}/invoices`, {
      method: "POST",
      json: input,
      headers: idempotent(key),
    }),
  updateInvoice: (orgId: string, id: string, input: InvoiceInput & { version: number }) =>
    apiFetch<Invoice>(`${org(orgId)}/invoices/${id}`, { method: "PUT", json: input }),
  invoiceAction: (orgId: string, id: string, action: InvoiceAction, version: number) =>
    apiFetch<Invoice>(`${org(orgId)}/invoices/${id}/actions/${action}`, {
      method: "POST",
      json: { version },
    }),
  recordPayment: (orgId: string, id: string, input: PaymentInput) =>
    apiFetch<Invoice>(`${org(orgId)}/invoices/${id}/payments`, {
      method: "POST",
      json: input,
    }),

  // Expenses
  listExpenses: (
    orgId: string,
    params: {
      q?: string;
      status?: ExpenseStatus;
      vendor_id?: string;
      category?: string;
      date_from?: string;
      date_to?: string;
    } = {},
  ) => apiFetch<Expense[]>(`${org(orgId)}/expenses${query(params)}`),
  getExpense: (orgId: string, id: string) => apiFetch<Expense>(`${org(orgId)}/expenses/${id}`),
  createExpense: (
    orgId: string,
    input: ExpenseInput,
    opts: { allowDuplicate?: boolean; key?: string } = {},
  ) =>
    apiFetch<Expense>(`${org(orgId)}/expenses${query({ allow_duplicate: opts.allowDuplicate })}`, {
      method: "POST",
      json: input,
      headers: idempotent(opts.key),
    }),
  updateExpense: (
    orgId: string,
    id: string,
    input: ExpenseInput & { version: number },
    opts: { allowDuplicate?: boolean } = {},
  ) =>
    apiFetch<Expense>(
      `${org(orgId)}/expenses/${id}${query({ allow_duplicate: opts.allowDuplicate })}`,
      { method: "PUT", json: input },
    ),
  expenseAction: (orgId: string, id: string, action: ExpenseAction, version: number) =>
    apiFetch<Expense>(`${org(orgId)}/expenses/${id}/actions/${action}`, {
      method: "POST",
      json: { version },
    }),
  setPaymentStatus: (
    orgId: string,
    id: string,
    input: {
      payment_status: PaymentStatus;
      version: number;
      account_id?: string;
      payment_date?: string;
      reference?: string;
    },
  ) =>
    apiFetch<Expense>(`${org(orgId)}/expenses/${id}/payment-status`, {
      method: "POST",
      json: input,
    }),
};
