/**
 * Communication channels (backend/app/api/routes/channels.py, messages.py; plan §8):
 * Gmail, Slack and WhatsApp connections, members' own addresses, and the
 * Inbox of messages they bring in.
 */

import { apiFetch, apiUrl } from "./client";
import type { Draft } from "./copilot";
import type { FinanceDocument } from "./documents";

export type Channel = "GMAIL" | "SLACK" | "WHATSAPP";
export type Source = "gmail" | "slack" | "whatsapp";

export interface Connection {
  channel: Channel;
  status: "ACTIVE" | "ERROR";
  account: string;
  display_name: string;
  connected_by: string | null;
  connected_by_me: boolean;
  connected_at: string;
  last_sync_at: string | null;
  last_error: string | null;
  settings: Record<string, string>;
}

export interface Identity {
  channel: Channel;
  address: string;
  linked_at: string;
}

export interface ChannelsOverview {
  available: { gmail: boolean; slack: boolean; whatsapp: boolean };
  connections: Connection[];
  mine: Identity[];
  can_manage: boolean;
  /** Webhook and redirect URLs to enter in Slack's and Meta's consoles (managers only). */
  webhooks: Record<string, string>;
}

export interface WhatsAppInput {
  phone_number_id: string;
  access_token?: string;
  template_name?: string;
  template_language?: string;
}

const base = (orgId: string) => `/organizations/${orgId}/channels`;

export const channelsApi = {
  overview: (orgId: string) => apiFetch<ChannelsOverview>(base(orgId)),
  syncGmail: (orgId: string) =>
    apiFetch<{ status: string }>(`${base(orgId)}/gmail/sync`, { method: "POST" }),
  connectWhatsApp: (orgId: string, input: WhatsAppInput) =>
    apiFetch<Connection>(`${base(orgId)}/whatsapp`, { method: "PUT", json: input }),
  disconnect: (orgId: string, channel: Channel) =>
    apiFetch<null>(`${base(orgId)}/${channel}`, { method: "DELETE" }),
  linkWhatsApp: (orgId: string, number: string) =>
    apiFetch<Identity>(`${base(orgId)}/me/whatsapp`, { method: "PUT", json: { number } }),
  unlink: (orgId: string, channel: Channel) =>
    apiFetch<null>(`${base(orgId)}/me/${channel}`, { method: "DELETE" }),
};

/** Browser navigations that start the Gmail grant and the Slack install. */
export const gmailConnectUrl = (orgId: string, next = "/integrations", replace = false) =>
  apiUrl("/integrations/gmail/connect", {
    organization_id: orgId,
    next,
    ...(replace && { replace: "true" }),
  });
export const slackConnectUrl = (orgId: string, next = "/integrations") =>
  apiUrl("/integrations/slack/connect", { organization_id: orgId, next });

export const CHANNEL_LABEL: Record<Channel | Source, string> = {
  GMAIL: "Gmail",
  SLACK: "Slack",
  WHATSAPP: "WhatsApp",
  gmail: "Gmail",
  slack: "Slack",
  whatsapp: "WhatsApp",
};

// --- Messages -----------------------------------------------------------------------------

export type MessageStatus =
  "RECEIVED" | "PROCESSING" | "NEEDS_REVIEW" | "DONE" | "IGNORED" | "FAILED";

export type MessageIntent = "documents" | "instruction" | "question" | "unclear" | "not_finance";
export type MessageFilter = "inbox" | "all" | "ignored";

export interface MessageAttachment {
  file_name: string;
  mime_type: string;
  size_bytes: number | null;
  document_id: string | null;
  error: string | null;
}

export interface Message {
  id: string;
  version: number;
  channel: Source;
  processing_status: MessageStatus;
  sender: string;
  sender_name: string;
  sender_kind: "member" | "external";
  member: string | null;
  subject: string;
  content: string;
  received_at: string;
  attachments: MessageAttachment[];
  intent: MessageIntent | null;
  summary: string;
  reply: string;
  draft: Draft | null;
  processing_error: string | null;
  processed_at: string | null;
  record_entity: RecordEntity | null;
  record_id: string | null;
}

export type RecordEntity = "invoice" | "expense" | "customer" | "vendor";

export interface MessageDetail {
  message: Message;
  documents: FinanceDocument[];
}

const messages = (orgId: string) => `/organizations/${orgId}/messages`;

export const messagesApi = {
  list: (orgId: string, show: MessageFilter) =>
    apiFetch<Message[]>(`${messages(orgId)}?${new URLSearchParams({ show })}`),
  get: (orgId: string, id: string) => apiFetch<MessageDetail>(`${messages(orgId)}/${id}`),
  resolve: (
    orgId: string,
    id: string,
    body: {
      version: number;
      resolution: "done" | "dismissed";
      record_entity?: RecordEntity;
      record_id?: string;
    },
  ) => apiFetch<MessageDetail>(`${messages(orgId)}/${id}/resolve`, { method: "POST", json: body }),
  reprocess: (orgId: string, id: string, version: number) =>
    apiFetch<MessageDetail>(`${messages(orgId)}/${id}/reprocess`, {
      method: "POST",
      json: { version },
    }),
};

/** Who sent it, in words: the member's or sender's name, else the address. */
export function senderLabel(m: Pick<Message, "sender" | "sender_name" | "member">): string {
  return m.sender_name || m.member || m.sender;
}
