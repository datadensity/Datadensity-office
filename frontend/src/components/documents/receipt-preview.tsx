"use client";

import Link from "next/link";
import { ProcessingBadge } from "@/components/documents/document-badges";
import { useOrganization } from "@/components/session/session-provider";
import { Panel } from "@/components/ui/panel";
import { documentsApi } from "@/lib/api/documents";
import { useResource } from "@/lib/use-resource";
import { DocumentPreview } from "./document-preview";

/** On an expense's page: the attached receipt or bill, shown inline. */
export function ReceiptPreview({ documentId }: { documentId: string }) {
  const org = useOrganization();
  const detail = useResource(() => documentsApi.get(org.id, documentId), `${org.id}:${documentId}`);
  const doc = detail.data?.document;

  return (
    <Panel title="Receipt" action={doc && <ProcessingBadge doc={doc} />}>
      {detail.error ? (
        <p className="text-[13px] text-muted">The attached document can&apos;t be shown.</p>
      ) : !doc ? (
        <p className="text-[13px] text-muted">Loading…</p>
      ) : (
        <div className="flex flex-col gap-4">
          <DocumentPreview
            url={documentsApi.fileUrl(org.id, doc.id)}
            mimeType={doc.mime_type}
            fileName={doc.file_name}
            className="max-h-[420px] h-[420px]"
          />
          <Link
            href={`/documents/${doc.id}`}
            className="truncate text-[12px] text-muted underline-offset-4 hover:text-accent hover:underline"
          >
            {doc.file_name} →
          </Link>
        </div>
      )}
    </Panel>
  );
}
