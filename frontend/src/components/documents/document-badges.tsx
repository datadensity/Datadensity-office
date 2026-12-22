import { Badge } from "@/components/ui/badge";
import {
  DOCUMENT_TYPE_LABEL,
  type DocumentType,
  type FinanceDocument,
  type ProcessingStatus,
} from "@/lib/api/documents";

type Tone = "neutral" | "accent" | "positive" | "negative";

const PROCESSING: Record<ProcessingStatus, [string, Tone]> = {
  QUEUED: ["Queued", "neutral"],
  PROCESSING: ["Reading", "accent"],
  NEEDS_REVIEW: ["Needs review", "accent"],
  LINKED: ["Recorded", "positive"],
  FAILED: ["Failed", "negative"],
};

export function ProcessingBadge({ doc }: { doc: FinanceDocument }) {
  if (doc.status === "ARCHIVED") return <Badge>Archived</Badge>;
  // Queued again after a failed attempt: say so, it is being retried.
  if (doc.processing_status === "QUEUED" && doc.processing_error) {
    return <Badge tone="accent">Retrying</Badge>;
  }
  const [label, tone] = PROCESSING[doc.processing_status];
  return <Badge tone={tone}>{label}</Badge>;
}

export function documentTypeLabel(type: DocumentType | null): string {
  return type ? DOCUMENT_TYPE_LABEL[type] : "—";
}
