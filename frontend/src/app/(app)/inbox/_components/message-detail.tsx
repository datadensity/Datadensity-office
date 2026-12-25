"use client";

import Link from "next/link";
import { notFound } from "next/navigation";
import { useState, type ReactNode } from "react";
import { ChannelTag, MessageStatusBadge } from "@/components/channels/message-badges";
import { DraftCard } from "@/components/copilot/draft-card";
import { ProcessingBadge } from "@/components/documents/document-badges";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { BackLink } from "@/components/ui/back-link";
import { Button } from "@/components/ui/button";
import { Loading } from "@/components/ui/loading";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import {
  CHANNEL_LABEL,
  messagesApi,
  senderLabel,
  type MessageDetail,
  type RecordEntity,
} from "@/lib/api/channels";
import { ApiError } from "@/lib/api/client";
import { canManage } from "@/lib/api/organizations";
import { formatDateTime } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

const RECORD_HREF: Record<RecordEntity, (id: string) => string> = {
  invoice: (id) => `/invoices/${id}`,
  expense: (id) => `/expenses/${id}`,
  customer: (id) => `/contacts/customers/${id}`,
  vendor: (id) => `/contacts/vendors/${id}`,
};

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <dt className="text-[10px] uppercase tracking-[0.16em] text-faint">{label}</dt>
      <dd className="break-words text-[13px] text-fg">{children}</dd>
    </div>
  );
}

export function MessageDetailView({ id }: { id: string }) {
  const org = useOrganization();
  const detail = useResource(() => messagesApi.get(org.id, id), `${org.id}:${id}`);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);

  if (detail.error instanceof ApiError && detail.error.status === 404) notFound();
  if (!detail.data) {
    return detail.error ? <ApiErrorAlert error={detail.error} /> : <Loading />;
  }
  const { message: m, documents } = detail.data;
  const waiting = m.processing_status === "NEEDS_REVIEW";
  const failed = m.processing_status === "FAILED";

  async function run(write: () => Promise<MessageDetail>) {
    setPending(true);
    setError(null);
    try {
      detail.set(await write());
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  const resolve = (
    resolution: "done" | "dismissed",
    record?: { entity: RecordEntity; id: string },
  ) =>
    run(() =>
      messagesApi.resolve(org.id, m.id, {
        version: m.version,
        resolution,
        ...(record && { record_entity: record.entity, record_id: record.id }),
      }),
    );

  return (
    <div className="flex flex-col gap-8">
      <BackLink href="/inbox">Inbox</BackLink>
      <PageHeader
        eyebrow={`Message · ${CHANNEL_LABEL[m.channel]}`}
        title={m.subject || `From ${senderLabel(m)}`}
        actions={
          <>
            {failed && canManage(org.role) && (
              <Button
                variant="secondary"
                disabled={pending}
                onClick={() => void run(() => messagesApi.reprocess(org.id, m.id, m.version))}
              >
                Process again
              </Button>
            )}
            {(waiting || failed) && (
              <Button
                variant="secondary"
                disabled={pending}
                onClick={() => void resolve("dismissed")}
              >
                Dismiss
              </Button>
            )}
          </>
        }
      />

      <ApiErrorAlert error={error} />

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="flex flex-col gap-6 lg:col-span-2">
          <Panel title="Message">
            <div className="flex flex-col gap-6">
              <dl className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
                <Fact label="From">{senderLabel(m)}</Fact>
                <Fact label="Address">{m.sender}</Fact>
                <Fact label="Received">{formatDateTime(m.received_at)}</Fact>
                <Fact label="Sender">
                  {m.sender_kind === "member" ? "Member" : "Outside the organisation"}
                </Fact>
              </dl>
              {m.content ? (
                <p className="whitespace-pre-wrap border-t border-line pt-5 text-[13px] leading-relaxed text-fg">
                  {m.content}
                </p>
              ) : (
                <p className="border-t border-line pt-5 text-[13px] text-faint">No text.</p>
              )}
              {m.attachments.length > 0 && (
                <ul className="divide-y divide-line border-t border-line">
                  {m.attachments.map((a, i) => (
                    <li
                      key={i}
                      className="flex items-baseline justify-between gap-4 py-2.5 text-[13px]"
                    >
                      {a.document_id ? (
                        <Link
                          href={`/documents/${a.document_id}`}
                          className="text-fg underline-offset-4 hover:text-accent hover:underline"
                        >
                          {a.file_name}
                        </Link>
                      ) : (
                        <span className="text-muted">{a.file_name}</span>
                      )}
                      <span className="shrink-0 text-[12px] text-faint">
                        {a.document_id ? "Filed in Documents" : (a.error ?? "Not filed yet")}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </Panel>

          {m.draft && waiting && (
            <Panel title="Proposed">
              <DraftCard draft={m.draft} onSaved={(record) => void resolve("done", record)} />
            </Panel>
          )}
        </div>

        <div className="flex flex-col gap-6">
          <Panel title="What Datadensity office did">
            <div className="flex flex-col gap-4 text-[13px]">
              <div className="flex items-center justify-between gap-3">
                <ChannelTag channel={m.channel} />
                <MessageStatusBadge message={m} />
              </div>
              {m.summary && <p className="text-fg">{m.summary}</p>}
              {m.record_entity && m.record_id && (
                <Link
                  href={RECORD_HREF[m.record_entity](m.record_id)}
                  className="text-accent underline underline-offset-4"
                >
                  Open the {m.record_entity}
                </Link>
              )}
              {m.reply && (
                <div className="flex flex-col gap-1.5 border-l-2 border-line-strong pl-3">
                  <span className="text-[10px] uppercase tracking-[0.16em] text-faint">
                    Answered on {CHANNEL_LABEL[m.channel]}
                  </span>
                  <p className="whitespace-pre-wrap text-muted">{m.reply}</p>
                </div>
              )}
              {m.processing_error && <Alert tone="negative">{m.processing_error}</Alert>}
              {m.sender_kind === "external" && (
                <p className="text-[12px] leading-relaxed text-faint">
                  Only members give instructions. From anyone else, Datadensity office files the documents
                  and reads nothing as a command.
                </p>
              )}
              {m.processed_at && (
                <p className="text-[12px] text-faint">Processed {formatDateTime(m.processed_at)}</p>
              )}
            </div>
          </Panel>

          {documents.length > 0 && (
            <Panel title="Documents">
              <ul className="divide-y divide-line text-[13px]">
                {documents.map((d) => (
                  <li key={d.id} className="flex items-center justify-between gap-3 py-2.5">
                    <Link
                      href={`/documents/${d.id}`}
                      className="truncate text-fg underline-offset-4 hover:text-accent hover:underline"
                    >
                      {d.file_name}
                    </Link>
                    <ProcessingBadge doc={d} />
                  </li>
                ))}
              </ul>
            </Panel>
          )}
        </div>
      </div>
    </div>
  );
}
