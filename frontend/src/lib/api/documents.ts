/**
 * Documents API (backend/app/api/routes/documents.py, plan §5).
 * Types mirror backend/app/api/schemas/documents.py.
 */

import { apiFetch, apiUrl } from "./client";
import type { Amount, LineInput, PaymentStatus } from "./finance";

export type DocumentType =
  | "sales_invoice"
  | "purchase_invoice"
  | "expense_receipt"
  | "payment_confirmation"
  | "credit_note"
  | "other";

export type ProcessingStatus = "QUEUED" | "PROCESSING" | "NEEDS_REVIEW" | "LINKED" | "FAILED";
export type DocumentStatus = "ACTIVE" | "ARCHIVED";
export type LinkedEntity = "expense" | "invoice";
export type DocumentFilter = "active" | "inbox" | "archived";

export interface FinanceDocument {
  id: string;
  version: number;
  status: DocumentStatus;
  file_name: string;
  mime_type: string;
  size_bytes: number;
  category: DocumentType | null;
  processing_status: ProcessingStatus;
  processing_error: string | null;
  linked_entity: LinkedEntity | null;
  linked_id: string | null;
  created_at: string;
  processed_at: string | null;
  summary: string | null;
  counterparty: string | null;
  document_number: string | null;
  document_date: string | null;
  total: Amount | null;
  currency: string | null;
}

export interface ExtractedLine {
  description: string;
  quantity: string;
  unit_price: string;
  tax_rate: string;
  amount: string;
}

/** What the AI read. Every value is text, "" when the document doesn't show it. */
export interface Extraction {
  document_type: DocumentType;
  summary: string;
  vendor_name: string;
  vendor_tax_id: string;
  vendor_email: string;
  customer_name: string;
  customer_tax_id: string;
  customer_email: string;
  document_number: string;
  issue_date: string;
  due_date: string;
  currency: string;
  subtotal: string;
  tax_total: string;
  total: string;
  line_items: ExtractedLine[];
  expense_category: string;
  payment_method: string;
  payment_reference: string;
  payment_date: string;
  amount_paid: string;
  paid_document_number: string;
  uncertain_fields: string[];
  model: string;
}

export type Severity = "error" | "warning" | "review";

export interface Issue {
  code: string;
  message: string;
  severity: Severity;
  field: string | null;
}

export interface ContactMatch {
  id: string;
  name: string;
  reasons: string[];
  exact: boolean;
}

export interface RecordRef {
  entity: "invoice" | "expense" | "document";
  id: string;
  label: string;
  reasons: string[];
}

export interface Review {
  issues: Issue[];
  flagged_fields: string[];
  vendor: ContactMatch | null;
  customer: ContactMatch | null;
  paid_invoice: RecordRef | null;
  duplicates: RecordRef[];
}

/** Pre-filled values for the expense or invoice form (same field names as the API). */
export interface ExpenseProposal {
  kind: "expense";
  values: {
    vendor_id: string | null;
    vendor_name: string | null;
    expense_date: string | null;
    category: string;
    description: string | null;
    reference: string | null;
    currency: string | null;
    payment_status: PaymentStatus;
    lines: LineInput[];
  };
}

export interface InvoiceProposal {
  kind: "invoice";
  values: {
    customer_id: string | null;
    customer_name: string | null;
    invoice_number: string | null;
    issue_date: string | null;
    due_date: string | null;
    currency: string | null;
    notes: string | null;
    lines: LineInput[];
  };
}

export interface PaymentProposal {
  kind: "payment";
  values: {
    invoice_id: string;
    amount: Amount | null;
    payment_date: string | null;
    payment_reference: string | null;
  };
}

export type Proposal = ExpenseProposal | InvoiceProposal | PaymentProposal;

export interface DocumentDetail {
  document: FinanceDocument;
  extraction: Extraction | null;
  review: Review | null;
  proposal: Proposal | null;
  linked: { entity: LinkedEntity; id: string; label: string } | null;
}

export const DOCUMENT_TYPE_LABEL: Record<DocumentType, string> = {
  sales_invoice: "Sales invoice",
  purchase_invoice: "Bill",
  expense_receipt: "Receipt",
  payment_confirmation: "Payment",
  credit_note: "Credit note",
  other: "Other",
};

/** Accepted by the backend (it checks the content, not the name). */
export const ACCEPTED_TYPES = "application/pdf,image/jpeg,image/png";

/** Still being read: worth polling. */
export function isPending(d: FinanceDocument): boolean {
  return d.processing_status === "QUEUED" || d.processing_status === "PROCESSING";
}

const base = (orgId: string) => `/organizations/${orgId}/documents`;

export const documentsApi = {
  list: (orgId: string, params: { show?: DocumentFilter; q?: string } = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter((e): e is [string, string] => Boolean(e[1])),
    );
    return apiFetch<FinanceDocument[]>(`${base(orgId)}${query.size ? `?${query}` : ""}`);
  },
  upload: (orgId: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return apiFetch<FinanceDocument>(base(orgId), { method: "POST", form });
  },
  get: (orgId: string, id: string) => apiFetch<DocumentDetail>(`${base(orgId)}/${id}`),
  /** For <iframe>/<img>: the browser sends the session cookie (same site). */
  fileUrl: (orgId: string, id: string) => apiUrl(`${base(orgId)}/${id}/file`),
  reprocess: (orgId: string, id: string) =>
    apiFetch<FinanceDocument>(`${base(orgId)}/${id}/reprocess`, { method: "POST" }),
  setArchived: (orgId: string, id: string, archived: boolean, version: number) =>
    apiFetch<FinanceDocument>(`${base(orgId)}/${id}/${archived ? "archive" : "restore"}`, {
      method: "POST",
      json: { version },
    }),
  link: (orgId: string, id: string, entity: LinkedEntity, recordId: string, version: number) =>
    apiFetch<FinanceDocument>(`${base(orgId)}/${id}/link`, {
      method: "POST",
      json: { entity, record_id: recordId, version },
    }),
};
