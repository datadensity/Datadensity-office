"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ProcessingBadge, documentTypeLabel } from "@/components/documents/document-badges";
import { UploadZone } from "@/components/documents/upload-zone";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization } from "@/components/session/session-provider";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/field";
import { Segmented } from "@/components/ui/segmented";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { documentsApi, isPending, type DocumentFilter } from "@/lib/api/documents";
import { formatDate } from "@/lib/locale";
import { readableAmount, readableDate } from "@/lib/readable";
import { useDebounced } from "@/lib/use-debounced";
import { useResource } from "@/lib/use-resource";

const FILTERS = [
  { value: "active", label: "All" },
  { value: "inbox", label: "Needs attention" },
  { value: "archived", label: "Archived" },
] as const satisfies readonly { value: DocumentFilter; label: string }[];

const POLL_MS = 3000;

export function DocumentsView() {
  const org = useOrganization();
  const [show, setShow] = useState<DocumentFilter>("active");
  const [q, setQ] = useState("");
  const query = useDebounced(q.trim());
  const documents = useResource(
    () => documentsApi.list(org.id, { show, q: query }),
    JSON.stringify([org.id, show, query]),
  );

  // While anything is still being read, refresh until it is done.
  const { reload } = documents;
  const pending = documents.data?.some(isPending) ?? false;
  useEffect(() => {
    if (!pending) return;
    const timer = setInterval(() => void reload(), POLL_MS);
    return () => clearInterval(timer);
  }, [pending, reload]);

  const filtered = show !== "active" || Boolean(query);

  return (
    <div className="flex flex-col gap-8">
      <UploadZone onUploaded={() => void reload()} />

      <div className="flex flex-wrap items-center justify-between gap-4">
        <Segmented label="Show" options={FILTERS} value={show} onChange={setShow} />
        <Input
          type="search"
          aria-label="Search documents"
          placeholder="File, vendor, customer, number"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className="w-72"
        />
      </div>

      <ApiErrorAlert error={documents.error} />

      {documents.data?.length === 0 ? (
        <EmptyState
          title={filtered ? "Nothing here" : "No documents yet"}
          description={
            filtered
              ? "Try another filter or search."
              : "Upload a bill, receipt or invoice above. Datadensity office reads it, checks the numbers and drafts the expense or invoice for you to confirm."
          }
        />
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>File</Th>
              <Th>Type</Th>
              <Th>From / to</Th>
              <Th>Date</Th>
              <Th>Status</Th>
              <Th align="right">Total</Th>
            </tr>
          </thead>
          <tbody>
            {documents.data?.map((d) => (
              <Tr key={d.id}>
                <Td className="max-w-72">
                  <Link
                    href={`/documents/${d.id}`}
                    className="block truncate text-fg underline-offset-4 hover:text-accent hover:underline"
                    title={d.file_name}
                  >
                    {d.file_name}
                  </Link>
                  <span className="text-[11px] text-faint">Uploaded {formatDate(d.created_at)}</span>
                </Td>
                <Td className="text-muted">{documentTypeLabel(d.category)}</Td>
                <Td className="text-muted">
                  {d.counterparty ?? "—"}
                  {d.document_number && (
                    <span className="ml-2 text-faint">#{d.document_number}</span>
                  )}
                </Td>
                <Td className="text-muted">{readableDate(d.document_date)}</Td>
                <Td>
                  <ProcessingBadge doc={d} />
                </Td>
                <Td align="right">{readableAmount(d.total, d.currency)}</Td>
              </Tr>
            ))}
            {!documents.data && !documents.error && (
              <Tr>
                <Td colSpan={6} className="text-muted">
                  Loading…
                </Td>
              </Tr>
            )}
          </tbody>
        </Table>
      )}
    </div>
  );
}
