"use client";

import { notFound } from "next/navigation";
import { useEffect, useState } from "react";
import { ProcessingBadge, documentTypeLabel } from "@/components/documents/document-badges";
import { DocumentPreview } from "@/components/documents/document-preview";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { BackLink } from "@/components/ui/back-link";
import { Button, buttonClass } from "@/components/ui/button";
import { Loading } from "@/components/ui/loading";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { ApiError } from "@/lib/api/client";
import { documentsApi, isPending, type FinanceDocument } from "@/lib/api/documents";
import { formatDate } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";
import { ExtractionPanel } from "./extraction-panel";
import { LinkRecord } from "./link-record";
import { NextStep } from "./next-step";
import { ReviewPanel } from "./review-panel";

const POLL_MS = 3000;

export function DocumentDetail({ id }: { id: string }) {
  const org = useOrganization();
  const detail = useResource(() => documentsApi.get(org.id, id), `${org.id}:${id}`);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);

  const { reload } = detail;
  const reading = detail.data ? isPending(detail.data.document) : false;
  useEffect(() => {
    if (!reading) return;
    const timer = setInterval(() => void reload(), POLL_MS);
    return () => clearInterval(timer);
  }, [reading, reload]);

  if (detail.error instanceof ApiError && detail.error.status === 404) notFound();
  if (!detail.data) {
    return detail.error ? <ApiErrorAlert error={detail.error} /> : <Loading />;
  }
  const { document: doc, extraction, review, proposal, linked } = detail.data;
  const archived = doc.status === "ARCHIVED";
  const fileUrl = documentsApi.fileUrl(org.id, doc.id);

  async function run(write: () => Promise<FinanceDocument>) {
    setPending(true);
    setError(null);
    try {
      await write();
      await reload();
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex flex-col gap-8">
      <BackLink href="/documents">Documents</BackLink>
      <PageHeader
        eyebrow={`${documentTypeLabel(doc.category)} · uploaded ${formatDate(doc.created_at)}`}
        title={doc.file_name}
        actions={
          <>
            <a href={fileUrl} target="_blank" rel="noreferrer" className={buttonClass("ghost")}>
              Open original
            </a>
            {!linked && !archived && !reading && (
              <Button
                variant="secondary"
                disabled={pending}
                onClick={() => void run(() => documentsApi.reprocess(org.id, doc.id))}
              >
                Read again
              </Button>
            )}
            {!linked && (
              <Button
                variant="secondary"
                disabled={pending}
                onClick={() =>
                  void run(() => documentsApi.setArchived(org.id, doc.id, !archived, doc.version))
                }
              >
                {archived ? "Restore" : "Archive"}
              </Button>
            )}
          </>
        }
      />

      <ApiErrorAlert error={error} />
      {reading && (
        <Alert>
          {doc.processing_error
            ? `Retrying: ${doc.processing_error}`
            : "Reading this document… this usually takes under a minute."}
        </Alert>
      )}
      {doc.processing_status === "FAILED" && (
        <Alert tone="negative">
          Couldn&apos;t read this document: {doc.processing_error ?? "unknown error"}. Read it
          again, or record it by hand.
        </Alert>
      )}

      <div className="grid gap-6 lg:grid-cols-5">
        <div className="lg:col-span-2">
          <Panel title="Original" action={<ProcessingBadge doc={doc} />}>
            <DocumentPreview url={fileUrl} mimeType={doc.mime_type} fileName={doc.file_name} />
          </Panel>
        </div>

        <div className="flex flex-col gap-6 lg:col-span-3">
          <NextStep doc={doc} proposal={proposal} review={review} linked={linked} />
          {review && <ReviewPanel review={review} />}
          {extraction && <ExtractionPanel extraction={extraction} review={review} />}
          {!linked && !archived && !reading && (
            <LinkRecord doc={doc} onLinked={() => void reload()} />
          )}
          <p className="text-[12px] leading-relaxed text-faint">
            Stored in your Google Drive folder. Version {doc.version}
            {doc.processed_at && ` · read ${formatDate(doc.processed_at)}`}
            {extraction?.model && ` by ${extraction.model}`}. The AI only reads; every number is
            checked by Datadensity office and nothing is recorded until you save it.
          </p>
        </div>
      </div>
    </div>
  );
}
