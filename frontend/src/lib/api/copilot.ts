/**
 * AI finance copilot (plan §6). The copilot only reads: a draft is the exact
 * body for the normal finance API, sent when the person confirms it.
 */

import { apiFetch } from "./client";
import type { Amount, ContactKind, LineInput, PaymentStatus } from "./finance";

export type Intent =
  | "create_invoice"
  | "record_expense"
  | "create_customer"
  | "create_vendor"
  | "update_invoice"
  | "record_payment"
  | "find_records"
  | "question"
  | "unclear";

export type DraftKind =
  | "invoice"
  | "expense"
  | "customer"
  | "vendor"
  | "invoice_update"
  | "payment";

export interface Turn {
  role: "user" | "assistant";
  text: string;
}

export interface InvoiceDraftValues {
  customer_id: string | null;
  invoice_number: string | null;
  issue_date: string;
  due_date: string | null;
  currency: string;
  notes: string | null;
  lines: LineInput[];
  version?: number; // updates only
}

export interface ExpenseDraftValues {
  vendor_id: string | null;
  expense_date: string;
  category: string;
  description: string | null;
  reference: string | null;
  currency: string;
  payment_status: PaymentStatus;
  /** When paid: the bank or cash account it was paid from. */
  payment_account_id?: string | null;
  lines: LineInput[];
}

/** A payment received against an invoice (`target_id`), into a bank or cash account. */
export interface PaymentDraftValues {
  amount: Amount;
  account_id: string | null;
  payment_date: string;
  reference: string | null;
  version: number;
}

export interface ContactDraftValues {
  name: string;
  email: string | null;
  phone: string | null;
  tax_id: string | null;
  currency: string | null;
  payment_terms_days: number | null;
}

interface DraftBase {
  title: string;
  ready: boolean;
  currency: string | null;
  totals: { subtotal: Amount; tax_total: Amount; total: Amount } | null;
  new_contact: { kind: ContactKind; name: string } | null;
  target_id: string | null;
  notes: string[];
  problems: string[];
}

export type Draft =
  | (DraftBase & {
      kind: "invoice" | "invoice_update";
      values: InvoiceDraftValues;
    })
  | (DraftBase & { kind: "expense"; values: ExpenseDraftValues })
  | (DraftBase & { kind: "payment"; values: PaymentDraftValues })
  | (DraftBase & { kind: "customer" | "vendor"; values: ContactDraftValues });

export type ColumnKind = "text" | "date" | "money" | "number" | "status";

export interface QueryResult {
  topic: string;
  title: string;
  columns: { key: string; label: string; kind: ColumnKind }[];
  rows: { cells: Record<string, string>; href: string | null }[];
  count: number;
  truncated: boolean;
  figures: { label: string; currency: string; amount: Amount }[];
  period_from: string | null;
  period_to: string | null;
  notes: string[];
}

export interface CopilotReply {
  intent: Intent;
  reply: string;
  draft: Draft | null;
  result: QueryResult | null;
  /** Where the reply was kept: its chat, and the reply's id there. */
  chat_id: string | null;
  message_id: string | null;
}

/** What a reply's draft became, kept with the chat (D-057). */
export interface SavedDraft {
  href: string;
  label: string;
  message: string;
  /** A new invoice or expense draft can go straight to the approval queue. */
  submit?: { entity: "invoice" | "expense"; id: string; version: number } | null;
  submitted?: boolean;
}

export interface ChatSummary {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "error";
  text: string;
  reply: CopilotReply | null;
  error_code: string | null;
  saved: SavedDraft | null;
  created_at: string;
}

export interface Chat extends ChatSummary {
  messages: ChatMessage[];
  /** The last question is still being answered. */
  waiting: boolean;
}

export const MAX_MESSAGE = 2000;

export const copilotApi = {
  /** Without a chat, the server starts one; the conversation so far is read from it. */
  ask: (orgId: string, message: string, chatId: string | null) =>
    apiFetch<CopilotReply>(`/organizations/${orgId}/copilot`, {
      method: "POST",
      json: { message, chat_id: chatId },
    }),
  chats: (orgId: string) => apiFetch<ChatSummary[]>(`/organizations/${orgId}/copilot/chats`),
  chat: (orgId: string, chatId: string) =>
    apiFetch<Chat>(`/organizations/${orgId}/copilot/chats/${chatId}`),
  deleteChat: (orgId: string, chatId: string) =>
    apiFetch<void>(`/organizations/${orgId}/copilot/chats/${chatId}`, { method: "DELETE" }),
  rememberSaved: (orgId: string, chatId: string, messageId: string, saved: SavedDraft) =>
    apiFetch<void>(
      `/organizations/${orgId}/copilot/chats/${chatId}/messages/${messageId}/saved`,
      { method: "PUT", json: { saved } },
    ),
};
