import Link from "next/link";

/** On a record's page: the uploaded document it came from or is attached to. */
export function SourceDocumentLink({ documentId }: { documentId: string | null }) {
  if (!documentId) return null;
  return (
    <div className="flex items-center justify-between gap-4 border-t border-line pt-5 text-[13px]">
      <span className="text-[11px] uppercase tracking-[0.16em] text-muted">Source document</span>
      <Link
        href={`/documents/${documentId}`}
        className="text-fg underline underline-offset-4 hover:text-accent"
      >
        View document
      </Link>
    </div>
  );
}
