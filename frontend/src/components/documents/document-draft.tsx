"use client";

import Link from "next/link";
import { useOrganization } from "@/components/session/session-provider";
import {
  documentsApi,
  type DocumentDetail,
  type ExpenseProposal,
  type InvoiceProposal,
} from "@/lib/api/documents";
import { useResource } from "@/lib/use-resource";

type Values<K> = K extends "expense" ? ExpenseProposal["values"] : InvoiceProposal["values"];

export interface DocumentDraft<K extends "expense" | "invoice"> {
  /** True while the document is loading; render the form only after. */
  loading: boolean;
  error: unknown;
  detail: DocumentDetail | null;
  /** The proposal's values, if the document proposes this kind of record. */
  fromDocument?: { id: string; values: Values<K> };
}

/** Loads `?document=<id>` for a "new record" page and returns its proposal. */
export function useDocumentDraft<K extends "expense" | "invoice">(
  documentId: string | null,
  kind: K,
): DocumentDraft<K> {
  const org = useOrganization();
  const doc = useResource(
    () => (documentId ? documentsApi.get(org.id, documentId) : Promise.resolve(null)),
    `${org.id}:${documentId}`,
  );
  const proposal = doc.data?.proposal;
  return {
    loading: Boolean(documentId) && doc.loading,
    error: doc.error,
    detail: doc.data,
    fromDocument:
      documentId && proposal?.kind === kind
        ? { id: documentId, values: proposal.values as Values<K> }
        : undefined,
  };
}

/** Says where the form's values came from, and what still needs a person. */
export function SourceDocumentNote({ detail }: { detail: DocumentDetail }) {
  const { document: doc, review } = detail;
  const flagged = review?.issues.length ?? 0;
  return (
    <div className="border border-line border-l-2 border-l-accent bg-surface px-4 py-3 text-[13px] text-muted">
      Pre-filled from{" "}
      <Link
        href={`/documents/${doc.id}`}
        className="text-fg underline underline-offset-4 hover:text-accent"
      >
        {doc.file_name}
      </Link>
      . Saving attaches the document to this record.
      {flagged > 0 && (
        <span className="text-fg">
          {" "}
          {flagged} check{flagged === 1 ? "" : "s"} flagged on the document: compare before saving.
        </span>
      )}
    </div>
  );
}
