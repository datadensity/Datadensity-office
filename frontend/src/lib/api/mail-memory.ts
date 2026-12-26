/**
 * The company memory (backend/app/api/routes/mail_memory.py; D-056, D-058): email,
 * Slack, WhatsApp and documents, kept for the copilot's search.
 */

import { apiFetch } from "./client";

export type MemorySource = "email" | "slack" | "records";

/** Bringing the past of one source in, newest first, a little at a time. */
export interface MemoryImport {
  source: MemorySource;
  state: "running" | "done" | "stopped" | "full" | "error";
  imported: number;
  /** The oldest item so far. */
  reached: string | null;
  error: string | null;
}

export interface CompanyMemory {
  enabled: boolean;
  /** A Voyage AI key is set on the server: search by meaning, not only words. */
  by_meaning: boolean;
  can_search: boolean;
  can_forget: boolean;
  emails: number;
  /** Slack messages. */
  slack: number;
  /** WhatsApp messages, and days of exported chats. */
  whatsapp: number;
  /** Documents that didn't come by email. */
  files: number;
  pieces: number;
  pieces_with_meaning: number;
  /** Documents whose kind and amount are known: they can be filtered. */
  documents: number;
  /** The oldest item. */
  since: string | null;
  /** How far back imports go; 0 = everything. */
  history_years: number;
  imports: MemoryImport[];
}

/** A chat added from WhatsApp's "Export chat" file. */
export interface ImportedChat {
  name: string;
  messages: number;
  days: number;
  first: string;
  last: string;
}

const base = (orgId: string) => `/organizations/${orgId}/mail-memory`;

export const memoryApi = {
  get: (orgId: string) => apiFetch<CompanyMemory>(base(orgId)),
  /** Past email, Slack messages and documents again; what is kept already is skipped. */
  importPast: (orgId: string) => apiFetch<null>(`${base(orgId)}/import`, { method: "POST" }),
  addWhatsAppChat: (orgId: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return apiFetch<ImportedChat>(`${base(orgId)}/whatsapp`, { method: "POST", form });
  },
  forget: (orgId: string) => apiFetch<null>(base(orgId), { method: "DELETE" }),
};
