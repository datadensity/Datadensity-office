/**
 * Bank and cash accounts (D-047). Balances are calculated by the API from the
 * transactions; a mistake is voided, never deleted.
 */

import { apiFetch } from "./client";
import type { Amount } from "./finance";

export type AccountKind = "BANK" | "CASH" | "CARD" | "WALLET";
export type AccountStatus = "ACTIVE" | "ARCHIVED";
export type Direction = "IN" | "OUT";
export type TransactionKind =
  | "RECEIPT"
  | "PAYMENT"
  | "TRANSFER_IN"
  | "TRANSFER_OUT"
  | "DEPOSIT"
  | "WITHDRAWAL";
export type TransactionStatus = "POSTED" | "VOID";

export const ACCOUNT_KINDS: readonly { value: AccountKind; label: string }[] = [
  { value: "BANK", label: "Bank account" },
  { value: "CASH", label: "Cash" },
  { value: "CARD", label: "Credit card" },
  { value: "WALLET", label: "Wallet / UPI" },
];

export const KIND_LABEL: Record<AccountKind, string> = Object.fromEntries(
  ACCOUNT_KINDS.map((k) => [k.value, k.label]),
) as Record<AccountKind, string>;

export const TRANSACTION_LABEL: Record<TransactionKind, string> = {
  RECEIPT: "Payment received",
  PAYMENT: "Bill paid",
  TRANSFER_IN: "Transfer in",
  TRANSFER_OUT: "Transfer out",
  DEPOSIT: "Money in",
  WITHDRAWAL: "Money out",
};

export interface Transaction {
  id: string;
  version: number;
  status: TransactionStatus;
  account_id: string;
  account_name: string | null;
  transaction_date: string;
  kind: TransactionKind;
  direction: Direction;
  amount: Amount;
  currency: string;
  invoice_id: string | null;
  expense_id: string | null;
  transfer_id: string | null;
  party: string | null;
  reference: string | null;
  description: string | null;
  void_reason: string | null;
  created_at: string;
}

export interface PassbookLine {
  transaction: Transaction;
  /** The balance after this line; null for void lines. */
  balance_after: Amount | null;
}

export interface BankAccount {
  id: string;
  version: number;
  status: AccountStatus;
  name: string;
  kind: AccountKind;
  bank_name: string | null;
  account_number: string | null;
  ifsc: string | null;
  currency: string;
  opening_balance: Amount;
  opening_date: string;
  is_default: boolean;
  notes: string | null;
  money_in: Amount;
  money_out: Amount;
  balance: Amount;
  created_at: string;
  updated_at: string;
  /** Oldest first. Present on single-account responses only. */
  passbook: PassbookLine[] | null;
}

export interface AccountInput {
  name: string;
  kind: AccountKind;
  bank_name?: string;
  account_number?: string;
  ifsc?: string;
  currency?: string;
  opening_balance?: Amount;
  opening_date?: string;
  notes?: string;
}

export interface EntryInput {
  kind: "DEPOSIT" | "WITHDRAWAL";
  account_id: string;
  transaction_date: string;
  amount: Amount;
  party?: string;
  reference?: string;
  description?: string;
}

export interface TransferInput {
  from_account_id: string;
  to_account_id: string;
  transaction_date: string;
  amount: Amount;
  reference?: string;
  description?: string;
}

const base = (orgId: string) => `/organizations/${orgId}/banking`;
const idempotent = (key?: string) => (key ? { "Idempotency-Key": key } : undefined);

export const bankingApi = {
  accounts: (orgId: string, includeArchived = false) =>
    apiFetch<BankAccount[]>(
      `${base(orgId)}/accounts${includeArchived ? "?include_archived=true" : ""}`,
    ),
  account: (orgId: string, id: string) => apiFetch<BankAccount>(`${base(orgId)}/accounts/${id}`),
  createAccount: (orgId: string, input: AccountInput, key?: string) =>
    apiFetch<BankAccount>(`${base(orgId)}/accounts`, {
      method: "POST",
      json: input,
      headers: idempotent(key),
    }),
  updateAccount: (orgId: string, id: string, input: AccountInput & { version: number }) =>
    apiFetch<BankAccount>(`${base(orgId)}/accounts/${id}`, { method: "PUT", json: input }),
  accountAction: (
    orgId: string,
    id: string,
    action: "default" | "archive" | "restore",
    version: number,
  ) =>
    apiFetch<BankAccount>(`${base(orgId)}/accounts/${id}/${action}`, {
      method: "POST",
      json: { version },
    }),
  transactions: (orgId: string, accountId?: string) =>
    apiFetch<Transaction[]>(
      `${base(orgId)}/transactions${accountId ? `?account_id=${encodeURIComponent(accountId)}` : ""}`,
    ),
  recordEntry: (orgId: string, input: EntryInput, key?: string) =>
    apiFetch<Transaction>(`${base(orgId)}/entries`, {
      method: "POST",
      json: input,
      headers: idempotent(key),
    }),
  transfer: (orgId: string, input: TransferInput, key?: string) =>
    apiFetch<Transaction[]>(`${base(orgId)}/transfers`, {
      method: "POST",
      json: input,
      headers: idempotent(key),
    }),
  void: (orgId: string, id: string, version: number, reason?: string) =>
    apiFetch<Transaction[]>(`${base(orgId)}/transactions/${id}/void`, {
      method: "POST",
      json: { version, reason: reason || undefined },
    }),
};

/** Signed amount for display: money out is negative. */
export function signed(t: Transaction): string {
  return t.direction === "OUT" ? `-${t.amount}` : t.amount;
}
