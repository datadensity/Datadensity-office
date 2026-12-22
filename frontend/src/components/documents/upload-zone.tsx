"use client";

import Link from "next/link";
import { useRef, useState, type DragEvent } from "react";
import { useOrganization } from "@/components/session/session-provider";
import { ApiError } from "@/lib/api/client";
import { ACCEPTED_TYPES, documentsApi, type FinanceDocument } from "@/lib/api/documents";
import { cn } from "@/lib/cn";

interface UploadResult {
  name: string;
  document?: FinanceDocument;
  error?: string;
  /** For duplicates: the document already holding this file. */
  existingId?: string;
}

/** Drop or pick PDFs and photos; each is uploaded and queued for reading. */
export function UploadZone({ onUploaded }: { onUploaded: () => void }) {
  const org = useOrganization();
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [results, setResults] = useState<UploadResult[]>([]);

  async function upload(files: File[]) {
    if (!files.length || busy) return;
    const done: UploadResult[] = [];
    for (const file of files) {
      setBusy(file.name);
      try {
        done.push({ name: file.name, document: await documentsApi.upload(org.id, file) });
      } catch (err) {
        const body = err instanceof ApiError ? err.body : null;
        done.push({
          name: file.name,
          error: body?.message ?? "Upload failed.",
          existingId:
            body?.code === "duplicate_document" ? String(body.details.document_id) : undefined,
        });
      }
      setResults([...done]);
    }
    setBusy(null);
    if (done.some((r) => r.document)) onUploaded();
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    void upload(Array.from(e.dataTransfer.files));
  }

  return (
    <div className="flex flex-col gap-3">
      <button
        type="button"
        onClick={() => input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        disabled={Boolean(busy)}
        className={cn(
          "flex w-full flex-col items-start gap-2 border border-dashed px-6 py-8 text-left transition-colors",
          dragging
            ? "border-accent bg-raised"
            : "border-line-strong hover:border-accent/60 hover:bg-surface",
          busy && "cursor-progress opacity-70",
        )}
      >
        <span className="h-px w-8 bg-accent" aria-hidden />
        <span className="text-[15px] text-fg">
          {busy ? `Uploading ${busy}…` : "Drop bills, receipts or invoices here"}
        </span>
        <span className="text-[12px] text-muted">
          PDF, JPEG or PNG · up to 10 MB (photos 5 MB) · or click to choose files
        </span>
      </button>
      <input
        ref={input}
        type="file"
        accept={ACCEPTED_TYPES}
        multiple
        className="sr-only"
        tabIndex={-1}
        aria-hidden
        onChange={(e) => {
          void upload(Array.from(e.target.files ?? []));
          e.target.value = "";
        }}
      />
      {results.length > 0 && (
        <ul className="flex flex-col border border-line text-[13px]" aria-live="polite">
          {results.map((r, i) => (
            <li
              key={`${r.name}-${i}`}
              className="flex items-center justify-between gap-4 border-b border-line px-4 py-2 last:border-b-0"
            >
              <span className="truncate text-fg">{r.name}</span>
              {r.document ? (
                <span className="shrink-0 text-positive">Uploaded · reading</span>
              ) : (
                <span className="shrink-0 text-negative">
                  {r.error}
                  {r.existingId && (
                    <Link
                      href={`/documents/${r.existingId}`}
                      className="ml-2 text-fg underline underline-offset-4 hover:text-accent"
                    >
                      Open
                    </Link>
                  )}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
