import { cn } from "@/lib/cn";

interface DocumentPreviewProps {
  /** documentsApi.fileUrl(...): the browser sends the session cookie (same site). */
  url: string;
  mimeType: string;
  fileName: string;
  className?: string;
}

/** The original file, inline: PDFs in the browser's viewer, images as they are. */
export function DocumentPreview({ url, mimeType, fileName, className }: DocumentPreviewProps) {
  if (mimeType === "application/pdf") {
    return (
      <iframe
        src={url}
        title={fileName}
        className={cn("h-[70vh] w-full border border-line bg-ink", className)}
      />
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element -- served by our API with the session cookie
    <img src={url} alt={fileName} className={cn("max-h-[70vh] w-full object-contain", className)} />
  );
}
