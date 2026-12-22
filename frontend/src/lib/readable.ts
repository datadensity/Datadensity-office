/**
 * Formatting for values read from documents by the AI. They are text and may
 * be unreadable ("1,180.00", "03/12/26"); show them as-is rather than as NaN
 * or "Invalid Date" — the review flags them.
 */

import { formatDate } from "./locale";
import { formatMoney } from "./money";

const NUMBER = /^-?\d+(\.\d+)?$/;
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

export function readableAmount(amount: string | null, currency: string | null): string {
  if (!amount) return "—";
  return NUMBER.test(amount) && currency ? formatMoney(amount, currency) : amount;
}

export function readableDate(value: string | null): string {
  if (!value) return "—";
  return ISO_DATE.test(value) && !Number.isNaN(Date.parse(value)) ? formatDate(value) : value;
}
