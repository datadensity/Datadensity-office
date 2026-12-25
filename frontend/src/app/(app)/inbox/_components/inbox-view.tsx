"use client";

import Link from "next/link";
import { useState } from "react";
import { ChannelTag, MessageStatusBadge } from "@/components/channels/message-badges";
import { ProcessingBadge, documentTypeLabel } from "@/components/documents/document-badges";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization } from "@/components/session/session-provider";
import { ButtonLink } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Segmented } from "@/components/ui/segmented";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { messagesApi, senderLabel, type Message, type MessageFilter } from "@/lib/api/channels";
import { documentsApi } from "@/lib/api/documents";
import { canManage } from "@/lib/api/organizations";
import { formatDateTime } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

const FILTERS = [
  { value: "inbox", label: "Needs you" },
  { value: "all", label: "All" },
  { value: "ignored", label: "Ignored" },
] as const satisfies readonly { value: MessageFilter; label: string }[];

const EMPTY: Record<MessageFilter, [string, string]> = {
  inbox: [
    "Nothing needs you",
    "Instructions sent on Gmail, Slack or WhatsApp become drafts here for you to confirm, and documents Datadensity office has read wait here for your review.",
  ],
  all: [
    "No messages yet",
    "Connect Gmail, Slack or WhatsApp in Integrations, then send Datadensity office a bill or an instruction.",
  ],
  ignored: [
    "Nothing ignored",
    "Messages with nothing for finance, from people outside the organisation, or dismissed by you.",
  ],
};

function headline(m: Message): string {
  const text = m.subject || m.content;
  if (text) return text;
  const n = m.attachments.length;
  return n ? `${n} attachment${n === 1 ? "" : "s"}` : "(empty message)";
}

export function InboxView() {
  const org = useOrganization();
  const [show, setShow] = useState<MessageFilter>("inbox");
  const messages = useResource(
    () => messagesApi.list(org.id, show),
    JSON.stringify([org.id, show]),
  );
  // "Needs you" is every queue: messages to confirm and uploaded documents to review.
  const documents = useResource(
    () => (show === "inbox" ? documentsApi.list(org.id, { show: "inbox" }) : Promise.resolve([])),
    JSON.stringify([org.id, show, "documents"]),
  );
  const [title, description] = EMPTY[show];
  const nothing = messages.data?.length === 0 && (show !== "inbox" || documents.data?.length === 0);

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <Segmented label="Messages" options={FILTERS} value={show} onChange={setShow} />
        <p className="text-[12px] text-faint">
          {canManage(org.role)
            ? "Messages from every channel."
            : "The messages you sent Datadensity office."}
        </p>
      </div>

      <ApiErrorAlert error={messages.error} />

      {nothing ? (
        <EmptyState
          title={title}
          description={description}
          action={
            show === "all" && canManage(org.role) ? (
              <ButtonLink href="/integrations" variant="secondary">
                Connect a channel
              </ButtonLink>
            ) : undefined
          }
        />
      ) : messages.data?.length === 0 ? null : (
        <Table>
          <thead>
            <tr>
              <Th>From</Th>
              <Th>Message</Th>
              <Th>Received</Th>
              <Th>Status</Th>
            </tr>
          </thead>
          <tbody>
            {messages.data?.map((m) => (
              <Tr key={m.id}>
                <Td className="w-[22%]">
                  <div className="flex flex-col gap-1">
                    <ChannelTag channel={m.channel} />
                    <span className="text-fg">{senderLabel(m)}</span>
                  </div>
                </Td>
                <Td>
                  <Link href={`/inbox/${m.id}`} className="group flex flex-col gap-1">
                    <span className="line-clamp-1 text-fg underline-offset-4 group-hover:text-accent group-hover:underline">
                      {headline(m)}
                    </span>
                    {m.summary && (
                      <span className="line-clamp-1 text-[12px] text-muted">{m.summary}</span>
                    )}
                  </Link>
                </Td>
                <Td className="whitespace-nowrap text-muted">{formatDateTime(m.received_at)}</Td>
                <Td>
                  <MessageStatusBadge message={m} />
                </Td>
              </Tr>
            ))}
            {!messages.data && !messages.error && (
              <Tr>
                <Td colSpan={4} className="text-muted">
                  Loading…
                </Td>
              </Tr>
            )}
          </tbody>
        </Table>
      )}

      {show === "inbox" && Boolean(documents.data?.length) && (
        <div className="flex flex-col gap-3">
          <h2 className="text-[11px] uppercase tracking-[0.18em] text-muted">
            Documents to review
          </h2>
          <Table>
            <thead>
              <tr>
                <Th>Document</Th>
                <Th>Type</Th>
                <Th>Uploaded</Th>
                <Th>Status</Th>
              </tr>
            </thead>
            <tbody>
              {documents.data?.map((d) => (
                <Tr key={d.id}>
                  <Td>
                    <Link
                      href={`/documents/${d.id}`}
                      className="line-clamp-1 text-fg underline-offset-4 hover:text-accent hover:underline"
                    >
                      {d.file_name}
                    </Link>
                  </Td>
                  <Td className="text-muted">{documentTypeLabel(d.category)}</Td>
                  <Td className="whitespace-nowrap text-muted">{formatDateTime(d.created_at)}</Td>
                  <Td>
                    <ProcessingBadge doc={d} />
                  </Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        </div>
      )}
    </div>
  );
}
