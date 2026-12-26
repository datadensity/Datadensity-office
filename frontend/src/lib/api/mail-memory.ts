/**
 * The mail memory (backend/app/api/routes/mail_memory.py; D-056): new email of the
 * connected mailbox, kept for the copilot's search.
 */

import { apiFetch } from "./client";

export interface MailMemory {
  enabled: boolean;
  /** A Voyage AI key is set on the server: search by meaning, not only words. */
  by_meaning: boolean;
  can_search: boolean;
  can_forget: boolean;
  emails: number;
  pieces: number;
  pieces_with_meaning: number;
  /** Emailed documents the reader has read: their amounts can be filtered. */
  documents: number;
  since: string | null;
}

const base = (orgId: string) => `/organizations/${orgId}/mail-memory`;

export const mailMemoryApi = {
  get: (orgId: string) => apiFetch<MailMemory>(base(orgId)),
  forget: (orgId: string) => apiFetch<null>(base(orgId), { method: "DELETE" }),
};
